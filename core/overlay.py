"""Диктум on the screen: the robot recorder that sits on top of other windows while Dictum's window is minimised (6.2).

macOS only. A borderless, non-activating NSPanel with a transparent WKWebView (static/app/overlay.html, drawn by
frontend/src/overlay) and a mouse view over it. The panel never becomes the key window, so the call keeps the keyboard.

- Where he sits (`Perch`): on the top edge of a window, standing at the bottom of the screen, or, when an app fills the
  whole screen, looking out from behind its lower edge. He can be dragged; let go, he falls to the next edge below.
  Window positions come from CGWindowListCopyWindowInfo, which needs no permission (titles and pictures would).
- Clicks: the page reports its hit areas and the panel ignores the mouse everywhere else, so the window under the
  transparent part gets its clicks.
- What he shows: `state_source()` (app.overlay_state), read on a worker thread a few times a second and pushed into the page.
- What he does goes to the app's own page as the same events the hot keys send (core/hotkeys.py), so there is one
  recording flow, whoever started it.

Everything here is a convenience: a failure is logged and the recording, the window and the hot keys go on without him.
Coordinates are the screen's, in points, from the top left of the main display with y down (as Quartz gives them); only
`Panel` converts to AppKit's.
"""
import json
import logging
import math
import os
import sys
import threading
import time
from collections import namedtuple

log = logging.getLogger("dictum.overlay")

# The picture (BOX in frontend/src/overlay/robot.js) at scale 1, and the panel around it.
BOX_W, BOX_H, SEAT, FEET = 240, 343, 255, 310
SCALE = 0.85
PANEL_W, PANEL_H = 880, 292
SEAT_Y = PANEL_H - (BOX_H - SEAT) * SCALE           # the seat, from the panel's top
STAND = (FEET - SEAT) * SCALE                       # the seat above the floor he stands on
HEAD = 150                                          # room his body needs above the seat
HALF = 56                                           # half of his body's width
PLATE = 340                                         # room the plate needs beside him

Win = namedtuple("Win", "id x y w h")               # front to back
Screen = namedtuple("Screen", "x y w h top")        # top: below the menu bar


def _inside(w, x, y):
    return w.x <= x <= w.x + w.w and w.y <= y <= w.y + w.h


def screen_at(screens, x, y):
    """The screen with this point, or the nearest one."""
    def far(s):
        dx = max(s.x - x, 0, x - (s.x + s.w))
        dy = max(s.y - y, 0, y - (s.y + s.h))
        return dx * dx + dy * dy
    return min(screens, key=far)


def filled(screen, windows):
    """An app fills this whole screen: there is no floor to stand on and no edge to sit on."""
    return any(w.x <= screen.x + 1 and w.y <= screen.y + 1 and w.x + w.w >= screen.x + screen.w - 1
               and w.y + w.h >= screen.y + screen.h - 1 for w in windows[:4])


def edge_free(windows, i, x, screens):
    """Can he sit on the top edge of windows[i] at x: inside it, in sight, with room for him above?"""
    w = windows[i]
    if not w.x + HALF <= x <= w.x + w.w - HALF:
        return False
    s = screen_at(screens, x, w.y)
    if w.y - HEAD < s.top or w.y > s.y + s.h - 40:
        return False
    return not any(_inside(f, x, w.y) for f in windows[:i])


class Perch:
    """Where he is. `x` is his middle, `y` his seat; `kind` is ledge | floor | peek | air."""
    GRAVITY, EASE, SNAP, PATIENCE = 3400.0, 16.0, 46, 0.5

    def __init__(self):
        self.kind, self.x, self.y = "floor", None, None
        self.window, self.dx = None, 0.0
        self.vy = 0.0
        self.held = False
        self.lost = 0.0
        self.lean = 0.0
        self.moving = False

    def appear(self, windows, screens):
        """The first time on the front window, if it leaves room above; after that wherever he was."""
        self.held, self.vy, self.lost = False, 0.0, 0.0
        if self.x is None:
            if windows and not filled(screen_at(screens, windows[0].x + windows[0].w / 2, windows[0].y + windows[0].h / 2), windows):
                w = windows[0]
                x = w.x + max(HALF + 10, w.w * .3)
                if edge_free(windows, 0, x, screens):
                    self._sit(w, x)
                    return
                s = screen_at(screens, w.x + w.w / 2, w.y + w.h / 2)
            else:
                s = screens[0] if not windows else screen_at(screens, windows[0].x + windows[0].w / 2, windows[0].y + windows[0].h / 2)
            self.x, self.y = s.x + s.w * .78, s.y + s.h - STAND
        if self.kind == "ledge" and any(w.id == self.window and edge_free(windows, i, w.x + self.dx, screens)
                                        for i, w in enumerate(windows)):
            w = next(w for w in windows if w.id == self.window)
            self._sit(w, w.x + self.dx)
            return
        self._ground(windows, screens)

    def _sit(self, w, x):
        self.kind, self.window, self.dx = "ledge", w.id, x - w.x
        self.x, self.y, self.vy, self.lost = x, w.y, 0.0, 0.0

    def _ground(self, windows, screens):
        self.kind, self.y = self._floor(windows, screens)
        self.window, self.vy = None, 0.0
        self._keep_in(screens)

    def _floor(self, windows, screens):
        s = screen_at(screens, self.x, self.y - 1)       # not the display below, when he is right at the edge
        return ("peek", s.y + s.h) if filled(s, windows) else ("floor", s.y + s.h - STAND)

    def _keep_in(self, screens):
        s = screen_at(screens, self.x, self.y - 10)
        self.x = min(max(self.x, s.x + HALF), s.x + s.w - HALF)

    def _below(self, windows, screens):
        """What he lands on from here: (kind, seat, window)."""
        kind, y = self._floor(windows, screens)
        best = (kind, y, None)
        if kind == "peek":
            return best
        for i, w in enumerate(windows):
            if self.y - self.SNAP <= w.y < best[1] and edge_free(windows, i, self.x, screens):
                best = ("ledge", w.y, w)
        return best

    def grab(self):
        self.held, self.kind, self.window, self.vy = True, "air", None, 0.0

    def drag(self, x, y):
        self.lean = max(-.22, min(.22, (x - self.x) * -.012))
        self.x, self.y = x, y

    def drop(self):
        self.held, self.vy, self.lean = False, 0.0, 0.0

    def step(self, dt, windows, screens):
        """One step; true when he moved."""
        was = (self.x, self.y, self.kind)
        if self.held:
            self.moving = True
            return True
        if self.kind == "ledge":
            i = next((i for i, w in enumerate(windows) if w.id == self.window), None)
            if i is not None and edge_free(windows, i, windows[i].x + self.dx, screens):
                w, self.lost = windows[i], 0.0
                tx, ty = w.x + self.dx, w.y
                k = 1 - math.exp(-dt * self.EASE)
                self.lean = max(-.2, min(.2, (self.x - tx) * .004))
                self.x += (tx - self.x) * k
                self.y += (ty - self.y) * k
                if abs(tx - self.x) + abs(ty - self.y) < .6:
                    self.x, self.y, self.lean = tx, ty, 0.0
            else:                                   # closed, covered or pushed up under the menu bar
                self.lost += dt
                if self.lost > self.PATIENCE:
                    self.kind, self.window, self.vy, self.lean = "air", None, 0.0, 0.0
        elif self.kind == "air":
            kind, y, w = self._below(windows, screens)
            self.vy += self.GRAVITY * dt
            self.y += self.vy * dt
            if self.y >= y:
                if w is not None:
                    self._sit(w, self.x)
                else:
                    self.kind, self.y, self.vy = kind, y, 0.0
                    self._keep_in(screens)
        else:
            self.kind, y = self._floor(windows, screens)
            self.y += (y - self.y) * (1 - math.exp(-dt * self.EASE))
            if abs(y - self.y) < .6:
                self.y = y
        now = (self.x, self.y, self.kind)
        self.moving = now != was or self.kind == "air"
        return now != was

    def side(self, screens):
        """The side of the plate: right, unless it would leave the screen there."""
        s = screen_at(screens, self.x, self.y - 10)
        room = s.x + s.w - self.x - 100 * SCALE
        return "right" if room >= PLATE or room >= self.x - s.x - 112 * SCALE else "left"

    def origin(self):
        """The panel's top left corner."""
        return round(self.x - PANEL_W / 2), round(self.y - SEAT_Y)


def hit(shapes, x, y):
    """The id of the first shape with this point (the page lists the buttons first), or None."""
    for s in shapes:
        if s["x"] <= x <= s["x"] + s["w"] and s["y"] <= y <= s["y"] + s["h"]:
            if s.get("round"):
                r = s["w"] / 2
                if math.hypot(x - s["x"] - r, y - s["y"] - r) > r:
                    continue
            return s["id"]
    return None


# The red button does the obvious thing for what is going on.
MAIN = {"idle": "record", "rec": "stop", "pause": "resume", "quiet": "keep", "whisper": "whisper_stop",
        "caught": "whisper_save", "done": "open_done", "error": "open_done"}

# ── what the page of the app is asked to do (App.svelte, onGlobalAction) ──
PAGE_ACTIONS = {"record": "record_quiet", "whisper": "whisper_quiet", "pause": "pause", "resume": "resume", "stop": "record_stop",
                "keep": "keep", "whisper_stop": "whisper_stop", "whisper_save": "whisper_save", "whisper_drop": "whisper_drop",
                "cancel_job": "cancel_job"}

_state_source = None


def set_state_source(fn):
    """app.py: what is going on, as a dict (see frontend/src/overlay/Overlay.svelte). Until it is set he stays away."""
    global _state_source
    _state_source = fn


class Overlay:
    """The logic between the panel, the perch and the app. Every method runs on the main thread, except `watch`."""
    REFRESH = .25                                   # how often the window list is read while nothing moves

    def __init__(self, panel, away, tell, forward, forget=None, turn_off=None, lang=None, call_main=None, call_later=None,
                 spawn=None, clock=time.monotonic, state_source=None):
        self.panel, self.away, self.tell, self.forward = panel, away, tell, forward
        self.forget, self.turn_off = forget or (lambda: None), turn_off or (lambda: None)
        self.lang = lang or (lambda: "en")
        self.call_main = call_main or (lambda fn, *a: fn(*a))
        self.call_later = call_later or (lambda delay, fn: None)
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.clock = clock
        self.read_state = state_source or (lambda: _state_source() if _state_source else None)
        self.perch = Perch()
        self.enabled = True
        self.dismissed = False                      # "Спрятать до следующего раза": until the window was open again
        self.visible = False
        self.ready = False
        self.state = {"mode": "idle"}
        self.shapes = []
        self.windows, self.screens = [], []
        self._last = self._read = clock()
        self._pushed = self._placed = self._pointed = None
        self._through = None
        self._press = None                          # (id, x, y, grab offset, dragging)
        self._stop = threading.Event()
        self._poked = 0.0

    # ── showing and hiding ──
    def refresh_visible(self):
        away = bool(self.away())
        if not away:
            self.dismissed = False
        want = self.enabled and away and not self.dismissed
        if want and not self.visible:
            state = self.read_state()
            if state is None:                       # the app itself has not started yet
                return
            self._look_around()
            self.perch.appear(self.windows, self.screens)
            self._pushed = self._placed = self._pointed = None
            self.panel.move(*self.perch.origin())
            self.panel.show()                       # when this fails he is not visible, so the next tick tries again
            self.visible = True
            self._through = None
            self._js("show", True)
            self.push(state)
            self._place()
        elif not want and self.visible:
            self.visible, self._press, self.perch.held = False, None, False
            self.panel.hide()
            self._js("show", False)
            if not away:
                self.forget()                       # the window is open: the finished transcript is in front of the user

    def _look_around(self):
        self.screens = self.panel.screens() or self.screens
        self.windows = self.panel.windows()
        self._read = self.clock()

    # ── the clock: returns how soon it wants to run again ──
    def tick(self):
        now = self.clock()
        dt, self._last = min(.05, max(0.0, now - self._last)), now
        self.refresh_visible()
        if not self.visible or not self.screens:
            return .4
        busy = self.perch.moving
        pause = .03 if busy and not self.perch.held else self.REFRESH if self.perch.kind == "ledge" else 2 * self.REFRESH
        if now - self._read >= pause:
            self._look_around()
        if self.perch.step(dt, self.windows, self.screens):
            self.panel.move(*self.perch.origin())
        self._place()
        near = self._pointer()
        return 1 / 60 if self.perch.moving else 1 / 20 if near else 1 / 10

    def run(self):
        try:
            delay = self.tick()
        except Exception:
            log.exception("The overlay stumbled")
            delay = 2.0
        if not self._stop.is_set():
            self.call_later(delay, self.run)

    def _place(self):
        place = {"kind": self.perch.kind, "side": self.perch.side(self.screens), "lean": round(self.perch.lean, 2)}
        if place != self._placed:
            self._placed = place
            self._js("place", place)

    def _local(self):
        x, y = self.panel.pointer()
        ox, oy = self.perch.origin()
        return x - ox, y - oy

    def _pointer(self):
        """Lets clicks through beside him, and tells the page where the pointer is; true when it is close."""
        x, y = self._local()
        over = hit(self.shapes, x, y)
        through = over is None and self._press is None
        if through != self._through:
            self._through = through
            self.panel.set_through(through)
        far = math.hypot(x - PANEL_W / 2, y - SEAT_Y + 90)
        if far > 620 and over is None:
            if self._pointed is not None:
                self._pointed = None
                self._js("away")
            return False
        seen = (round(x / 8), round(y / 8), over)
        if seen != self._pointed:
            self._pointed = seen
            self._js("pointer", round(x), round(y), over is not None, over)
        return far < 300

    # ── the page ──
    def _js(self, name, *args):
        if self.ready or name == "ready":
            self.panel.js(f"window.overlay&&overlay.{name}({','.join(json.dumps(a, ensure_ascii=False) for a in args)})")

    def on_message(self, message):
        kind = message.get("type")
        if kind == "shapes":
            self.shapes = [s for s in message.get("shapes") or [] if s.get("w") and s.get("h")]
        elif kind == "ready":
            self.ready, self._pushed, self._placed, self._pointed = True, None, None, None
            if self.visible:
                self._js("show", True)
                self.push(self.state)
                self._place()
        elif kind == "error":
            log.warning("The robot can't be drawn here, only his controls: %s", message.get("message"))

    def push(self, state):
        if state is None:
            return
        state = {**state, "lang": self.lang()}
        self.state = state
        text = json.dumps(state, sort_keys=True)
        if self.visible and self.ready and text != self._pushed:
            self._pushed = text
            self._js("push", state)

    def watch(self):
        """Worker thread: read the state often enough for the levels to move, seldom when nothing happens."""
        while not self._stop.is_set():
            mode = "idle"
            if self.visible:
                try:
                    state = self.read_state() or {"mode": "idle"}
                    mode = state["mode"]
                    self.call_main(self.push, state)
                    if mode == "parse" and self.clock() - self._poked > 1.0:
                        self._poked = self.clock()  # a hidden page's timers are slow: it picks up the finished whisper now
                        self.tell("poke")
                except Exception:
                    log.exception("Could not read the state for the overlay")
            self._stop.wait(.1 if mode in ("rec", "whisper") else .35)

    def stop(self):
        self._stop.set()

    # ── the mouse ──
    def mouse_down(self, x, y):
        """x, y in the panel."""
        what = hit(self.shapes, x, y)
        if what is None:
            return
        gx, gy = self.panel.pointer()
        self._press = {"id": what, "at": (gx, gy), "off": (self.perch.x - gx, self.perch.y - gy), "drag": False}
        if what not in ("body", "plate"):
            self._js("press", what)

    def mouse_dragged(self):
        p = self._press
        if p is None or p["id"] not in ("body", "button"):
            return
        x, y = self.panel.pointer()
        if not p["drag"]:
            if math.hypot(x - p["at"][0], y - p["at"][1]) < 5:
                return
            p["drag"] = True
            self.perch.grab()
        self.perch.drag(x + p["off"][0], y + p["off"][1])
        self.panel.move(*self.perch.origin())
        self._place()

    def mouse_up(self, x, y, clicks=1):
        p, self._press = self._press, None
        if p is None:
            return
        if p["drag"]:
            self.perch.drop()
            self._look_around()
            self._last = self.clock()
        elif hit(self.shapes, x, y) == p["id"]:
            if p["id"] == "body":
                if clicks >= 2:
                    self.act("open")
                else:
                    self._js("poke")
            elif p["id"] == "button":
                self.act(MAIN.get(self.state.get("mode")))
            elif p["id"] != "plate":
                self.act(p["id"])

    def act(self, what):
        """A button of his, or an item of his menu."""
        if what in PAGE_ACTIONS:
            action, detail = PAGE_ACTIONS[what], {}
            if what == "cancel_job":
                detail = {"job": self.state.get("job")}
            self.spawn(lambda: self.tell(action, **detail))
        elif what == "open":
            self.spawn(lambda: self.forward(None))
        elif what == "open_done":
            source = self.state.get("source_id")
            self.spawn(lambda: self.forward("open_meeting", id=source))
        elif what == "dismiss":
            self.forget()
        elif what == "ov_open":
            self.act("open")
        elif what == "ov_hide":
            self.dismissed = True
            self.refresh_visible()
        elif what == "ov_off":
            self.enabled = False
            self.refresh_visible()
            self.spawn(self.turn_off)


# ── AppKit ───────────────────────────────────────────────────────────────────

MENU = ("ov_open", None, "ov_hide", "ov_off")
_classes = None


def _objc_classes():
    """The Objective-C classes, defined once per process."""
    global _classes
    if _classes is None:
        from AppKit import NSPanel, NSView, NSWindowOcclusionStateVisible
        from Foundation import NSObject
        import objc

        class DictumOverlayPanel(NSPanel):
            def canBecomeKeyWindow(self):
                return False

            def canBecomeMainWindow(self):
                return False

            def occlusionState(self):
                """macOS takes a window with nothing painted in it for a covered one, and WebKit then never paints: he would
                never appear. On the screen means visible here; he is above everything that could cover him."""
                return NSWindowOcclusionStateVisible if self.isVisible() else 0

        class DictumOverlayMouse(NSView):
            """Covers the web view and takes the mouse: a panel that is never key gets no clicks in a WKWebView."""

            def isFlipped(self):
                return True

            def acceptsFirstMouse_(self, event):
                return True

            @objc.python_method
            def _safely(self, fn, *args):
                try:
                    fn(*args)
                except Exception:
                    log.exception("Mouse handling failed")

            @objc.python_method
            def _at(self, event):
                p = self.convertPoint_fromView_(event.locationInWindow(), None)
                return p.x, p.y

            def mouseDown_(self, event):
                self._safely(self.owner.mouse_down, *self._at(event))

            def mouseDragged_(self, event):
                self._safely(self.owner.mouse_dragged)

            def mouseUp_(self, event):
                self._safely(self.owner.mouse_up, *self._at(event), event.clickCount())

            def rightMouseDown_(self, event):
                self._safely(self.panel.popup, event)

        class DictumOverlayBridge(NSObject):
            """Messages from the page, and the menu's items."""

            def userContentController_didReceiveScriptMessage_(self, controller, message):
                try:
                    self.owner.on_message(json.loads(str(message.body())))
                except Exception:
                    log.exception("Bad message from the overlay page")

            def pick_(self, sender):
                try:
                    self.owner.act(MENU[int(sender.tag())])
                except Exception:
                    log.exception("Overlay menu action failed")

        _classes = (DictumOverlayPanel, DictumOverlayMouse, DictumOverlayBridge)
    return _classes


class Panel:
    """The NSPanel with the page in it. Main thread only."""

    def __init__(self, url, strings=None):
        self.url, self.strings = url, strings or (lambda: {})
        self.owner = None
        self._panel = self._web = self._mouse = self._bridge = None

    def _build(self):
        from AppKit import (NSBackingStoreBuffered, NSColor, NSMakeRect, NSStatusWindowLevel, NSView,
                            NSWindowAnimationBehaviorNone, NSWindowCollectionBehaviorCanJoinAllSpaces,
                            NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorIgnoresCycle,
                            NSWindowCollectionBehaviorStationary, NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel)
        from Foundation import NSURL, NSURLRequest
        import WebKit
        PanelClass, Mouse, Bridge = _objc_classes()
        rect = NSMakeRect(0, 0, PANEL_W, PANEL_H)
        panel = PanelClass.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
        panel.setReleasedWhenClosed_(False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(False)
        panel.setLevel_(NSStatusWindowLevel)                      # above the Dock, below menus
        panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | NSWindowCollectionBehaviorStationary | NSWindowCollectionBehaviorIgnoresCycle)
        panel.setHidesOnDeactivate_(False)
        panel.setCanHide_(False)                                  # he stays when Dictum itself is hidden (⌘H)
        panel.setAnimationBehavior_(NSWindowAnimationBehaviorNone)
        panel.setIgnoresMouseEvents_(True)

        bridge = Bridge.alloc().init()
        bridge.owner = self.owner
        config = WebKit.WKWebViewConfiguration.alloc().init()
        config.userContentController().addScriptMessageHandler_name_(bridge, "dictum")
        web = WebKit.WKWebView.alloc().initWithFrame_configuration_(rect, config)
        web.setValue_forKey_(False, "drawsBackground")
        mouse = Mouse.alloc().initWithFrame_(rect)
        mouse.owner, mouse.panel = self.owner, self
        content = NSView.alloc().initWithFrame_(rect)
        content.addSubview_(web)
        content.addSubview_(mouse)
        panel.setContentView_(content)
        web.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(self.url)))
        self._panel, self._web, self._mouse, self._bridge = panel, web, mouse, bridge

    def show(self):
        if self._panel is None:
            self._build()
            self.move(*self._origin)
        self._panel.orderFrontRegardless()
        self._occlusion_changed()

    def hide(self):
        if self._panel is not None:
            self._panel.orderOut_(None)
            self._occlusion_changed()

    def _occlusion_changed(self):
        """Has the web view read occlusionState again."""
        from AppKit import NSNotificationCenter, NSWindowDidChangeOcclusionStateNotification
        NSNotificationCenter.defaultCenter().postNotificationName_object_(NSWindowDidChangeOcclusionStateNotification, self._panel)

    def move(self, x, y):
        self._origin = (x, y)
        if self._panel is not None:
            self._panel.setFrameOrigin_((x, self._height() - y - PANEL_H))

    def js(self, code):
        if self._web is not None:
            self._web.evaluateJavaScript_completionHandler_(code, None)

    def set_through(self, on):
        if self._panel is not None:
            self._panel.setIgnoresMouseEvents_(bool(on))

    def _height(self):
        from AppKit import NSScreen
        return NSScreen.screens()[0].frame().size.height           # y is counted from the main display's top

    def pointer(self):
        from AppKit import NSEvent
        p = NSEvent.mouseLocation()
        return p.x, self._height() - p.y

    def screens(self):
        from AppKit import NSScreen
        out, height = [], self._height()
        for s in NSScreen.screens():
            f, v = s.frame(), s.visibleFrame()
            out.append(Screen(f.origin.x, height - f.origin.y - f.size.height, f.size.width, f.size.height,
                              height - v.origin.y - v.size.height))
        return out

    def windows(self):
        """Other apps' ordinary windows on this space, front to back."""
        import Quartz
        rows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []
        out, own = [], os.getpid()
        for r in rows:
            if r.get("kCGWindowLayer") != 0 or r.get("kCGWindowOwnerPID") == own or float(r.get("kCGWindowAlpha", 1)) < .1:
                continue
            b = r.get("kCGWindowBounds") or {}
            w = Win(int(r.get("kCGWindowNumber", 0)), float(b.get("X", 0)), float(b.get("Y", 0)), float(b.get("Width", 0)), float(b.get("Height", 0)))
            if w.w >= 260 and w.h >= 160:
                out.append(w)
        return out

    def popup(self, event):
        from AppKit import NSMenu, NSMenuItem
        titles = self.strings()
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        for i, key in enumerate(MENU):
            if key is None:
                menu.addItem_(NSMenuItem.separatorItem())
                continue
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(titles.get("menu." + key, key), "pick:", "")
            item.setTarget_(self._bridge)
            item.setTag_(i)
            menu.addItem_(item)
        NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self._mouse)


def window_away(window, title="Dictum"):
    """() → is the app's own window minimised, or the whole app hidden (⌘H)?"""
    found = {}

    def away():
        from AppKit import NSApp
        native = found.get("w") or getattr(window, "native", None)
        if native is None:
            native = next((w for w in NSApp.windows() if str(w.title()) == title), None)
        found["w"] = native
        return native is not None and bool(native.isMiniaturized() or NSApp.isHidden())
    return away


def start(url, window, tell, forward, lang, strings, forget=None, turn_off=None, enabled=True):
    """Create the overlay (the panel itself is built the first time he appears). Call on any thread, off macOS never."""
    from PyObjCTools import AppHelper
    panel = Panel(f"{url.rstrip('/')}/static/app/overlay.html?k={SCALE}&lang={lang()}", strings)
    ov = Overlay(panel, window_away(window), tell, forward, forget=forget, turn_off=turn_off, lang=lang,
                 call_main=AppHelper.callAfter, call_later=AppHelper.callLater)
    panel.owner = ov
    ov.enabled = enabled
    AppHelper.callAfter(ov.run)
    threading.Thread(target=ov.watch, name="overlay-state", daemon=True).start()
    return ov


def supported():
    return sys.platform == "darwin"
