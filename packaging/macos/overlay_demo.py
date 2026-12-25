"""Try the robot on the screen without starting Dictum: the real panel (core/overlay.py), made-up recordings.

    /Applications/Dictum.app/Contents/Resources/python/bin/python3 packaging/macos/overlay_demo.py

Nothing is recorded and nothing is saved. "Больше не показывать" in his menu (right click), or closing the Terminal window,
ends it. --tour goes through every state by itself; --seconds N quits after N seconds; --check FOLDER goes through every
state once, clicks and drags him with made-up mouse events, saves what the panel shows and a report, and quits.
"""
import argparse
import functools
import http.server
import json
import logging
import math
import os
import random
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from core import overlay  # noqa: E402
from core.hotkeys import menu_strings  # noqa: E402

SAID = {"ru": "Напомни завтра в десять позвонить на площадку насчёт депозита", "en": "Remind me to call the venue about the deposit tomorrow at ten"}
TITLE = {"ru": "Позвонить на площадку насчёт депозита", "en": "Call the venue about the deposit"}
TOUR = [("idle", 4), ("rec", 9), ("pause", 5), ("rec", 4), ("quiet", 6), ("work", 7), ("done", 7), ("whisper", 7), ("caught", 6), ("error", 5)]


class Pretend:
    """A Dictum that only pretends to record."""

    def __init__(self, lang):
        self.lang, self.mode, self.since, self.elapsed = lang, "idle", time.monotonic(), 0.0

    def go(self, mode):
        if self.mode == "rec":
            self.elapsed += time.monotonic() - self.since
        if mode == "rec" and self.mode not in ("pause", "quiet"):
            self.elapsed = 0.0
        self.mode, self.since = mode, time.monotonic()

    def state(self):
        t = time.monotonic() - self.since
        if self.mode == "rec":
            talk = .5 + .5 * math.sin(t * .8)
            level = lambda k: round(max(0, min(1, k * (.35 + .65 * random.random()))), 2)  # noqa: E731
            return {"mode": "rec", "elapsed": int(self.elapsed + t), "sys": level(talk), "mic": level(1 - talk)}
        if self.mode == "pause":
            return {"mode": "pause", "elapsed": int(self.elapsed)}
        if self.mode == "quiet":
            return {"mode": "quiet", "elapsed": int(self.elapsed), "left": int(408 - t)}
        if self.mode == "work":
            if t > 6:
                self.go("done")
            return {"mode": "work", "progress": min(100, int(t / 6 * 100)), "job": "demo", "what": "transcribe"}
        if self.mode == "whisper":
            words = SAID[self.lang].split()
            if t > 5.5:
                self.go("caught")
            return {"mode": "whisper", "text": " ".join(words[:int(t * 2)])}
        if self.mode == "caught":
            due = time.mktime((*time.localtime(time.time() + 86400)[:3], 10, 0, 0, 0, 0, -1))
            return {"mode": "caught", "items": [{"kind": "remind", "title": TITLE[self.lang], "due_at": due}]}
        return {"mode": self.mode, "source_id": "demo"}

    def do(self, action, **detail):
        print("  ->", action, detail or "", flush=True)
        self.go({"record_quiet": "rec", "resume": "rec", "keep": "rec", "pause": "pause", "record_stop": "work", "whisper_quiet": "whisper",
                 "whisper_stop": "caught"}.get(action, "idle" if action != "poke" else self.mode))


class Quiet(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".woff2": "font/woff2"}

    def log_message(self, *args):
        pass


def check(ov, pretend, folder, done):
    """On its own thread: the real panel, state by state."""
    from AppKit import NSBitmapImageFileTypePNG, NSBitmapImageRep, NSEvent, NSEventTypeLeftMouseDown, NSEventTypeLeftMouseDragged, NSEventTypeLeftMouseUp
    from PyObjCTools import AppHelper
    os.makedirs(folder, exist_ok=True)
    report = {"macos": os.popen("sw_vers -productVersion").read().strip(), "steps": [], "problems": []}

    def on_main(fn):
        ready, out = threading.Event(), {}

        def run():
            try:
                out["value"] = fn()
            except Exception as e:
                out["error"] = f"{type(e).__name__}: {e}"
            ready.set()
        AppHelper.callAfter(run)
        if not ready.wait(10):
            out["error"] = "the main thread did not answer"
        if "error" in out:
            report["problems"].append(out["error"])
        return out.get("value")

    def snapshot(name):
        ready = threading.Event()

        def save(image, error):
            try:
                if image is None:
                    raise RuntimeError(str(error))
                rep = NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
                rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(os.path.join(folder, name + ".png"), True)
            except Exception as e:
                report["problems"].append(f"snapshot {name}: {e}")
            ready.set()
        on_main(lambda: ov.panel._web.takeSnapshotWithConfiguration_completionHandler_(None, save))
        ready.wait(10)

        try:                                          # what the window server has for our own window
            import Quartz
            image = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, ov.panel._panel.windowNumber(),
                                                   Quartz.kCGWindowImageBoundsIgnoreFraming)
            rep = NSBitmapImageRep.alloc().initWithCGImage_(image)
            rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(os.path.join(folder, name + "-window.png"), True)
        except Exception as e:
            report["window_image"] = f"{type(e).__name__}: {e}"

    def probe(name):
        import base64
        import WebKit
        ready, out = threading.Event(), {}

        def got(value, error):
            out["value"], out["error"] = value, error
            ready.set()
        on_main(lambda: ov.panel._web.callAsyncJavaScript_arguments_inFrame_inContentWorld_completionHandler_(
            "return await window.overlay.probe()", None, None, WebKit.WKContentWorld.pageWorld(), got))
        ready.wait(10)
        try:
            data = json.loads(str(out["value"]))
            picture = data.pop("picture") or ""
            with open(os.path.join(folder, name + "-robot.png"), "wb") as f:
                f.write(base64.b64decode(picture.split(",")[1]))
            report.setdefault("probe", {})[name] = data
        except Exception as e:
            report["problems"].append(f"probe {name}: {e} {out.get('error')}")

    def note(name):
        def read():
            w = ov.panel._panel
            f = w.frame()
            return {"step": name, "mode": ov.state.get("mode"), "kind": ov.perch.kind, "seat": [round(ov.perch.x), round(ov.perch.y)],
                    "frame": [f.origin.x, f.origin.y, f.size.width, f.size.height], "visible": bool(w.isVisible()), "key": bool(w.isKeyWindow()),
                    "through": bool(w.ignoresMouseEvents()), "shapes": [s["id"] for s in ov.shapes]}
        report["steps"].append(on_main(read))

    def mouse(kind, x, y, clicks=1):
        w = ov.panel._panel
        w.sendEvent_(NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
            kind, (x, overlay.PANEL_H - y), 0, time.time(), w.windowNumber(), None, 0, clicks, 1.0))

    def click(shape):
        s = next((s for s in ov.shapes if s["id"] == shape), None)
        if s is None:
            report["problems"].append(f"no {shape} to click")
            return
        x, y = s["x"] + s["w"] / 2, s["y"] + s["h"] / 2
        on_main(lambda: (mouse(NSEventTypeLeftMouseDown, x, y), mouse(NSEventTypeLeftMouseUp, x, y)))
        time.sleep(1.2)

    try:
        deadline = time.time() + 20
        while not ov.ready and time.time() < deadline:
            time.sleep(.1)
        report["ready_after"] = round(20 - (deadline - time.time()), 1)
        report["screens"] = [list(s) for s in on_main(ov.panel.screens) or []]
        report["windows"] = [list(w) for w in on_main(ov.panel.windows) or []]
        report["pointer"] = on_main(ov.panel.pointer)
        time.sleep(1)
        for mode in ("idle", "rec", "pause", "quiet", "work", "done", "whisper", "caught", "error"):
            pretend.go(mode)
            time.sleep(1.8 if mode != "whisper" else 3)
            note(mode)
            snapshot(mode)
            probe(mode)
        pretend.go("rec")
        time.sleep(1)
        for shape, want in (("pause", "pause"), ("resume", "rec"), ("button", "work")):
            click(shape)
            if pretend.mode != want:
                report["problems"].append(f"clicked {shape}: {pretend.mode}, not {want}")
        pretend.go("idle")
        time.sleep(.6)
        real, spot = ov.panel.pointer, {"at": None}                 # the drag follows a made-up pointer, not the user's
        spot["at"] = (ov.perch.x, ov.perch.y - 100)
        ov.panel.pointer = lambda: spot["at"]
        x, y = overlay.PANEL_W / 2, overlay.SEAT_Y - 100
        on_main(lambda: mouse(NSEventTypeLeftMouseDown, x, y))
        for i in range(12):
            spot["at"] = (spot["at"][0] + 12, spot["at"][1] - 9)
            on_main(lambda: mouse(NSEventTypeLeftMouseDragged, x, y))
            time.sleep(.03)
        time.sleep(.4)
        note("held")
        snapshot("held")
        on_main(lambda: mouse(NSEventTypeLeftMouseUp, x, y))
        ov.panel.pointer = real
        time.sleep(1.6)
        note("landed")
        snapshot("landed")
        t0, c0 = time.time(), time.process_time()
        time.sleep(4)
        report["cpu_idle_percent"] = round((time.process_time() - c0) / (time.time() - t0) * 100, 1)
        pretend.go("rec")
        t0, c0 = time.time(), time.process_time()
        time.sleep(4)
        report["cpu_recording_percent"] = round((time.process_time() - c0) / (time.time() - t0) * 100, 1)
    except Exception as e:
        logging.exception("The check stumbled")
        report["problems"].append(f"{type(e).__name__}: {e}")
    with open(os.path.join(folder, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("  problems:", report["problems"] or "none", flush=True)
    done()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lang", choices=["ru", "en"], default="ru")
    p.add_argument("--tour", action="store_true")
    p.add_argument("--seconds", type=float, default=0)
    p.add_argument("--check", metavar="FOLDER")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="  %(levelname)s %(name)s: %(message)s")

    from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
    from PyObjCTools import AppHelper
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=ROOT))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    app.finishLaunching()

    pretend = Pretend(args.lang)
    overlay.set_state_source(pretend.state)
    quit_app = lambda *a: AppHelper.callAfter(AppHelper.stopEventLoop)      # noqa: E731
    ov = overlay.start(f"http://127.0.0.1:{server.server_port}", None, tell=pretend.do, forward=lambda *a, **k: pretend.do("open"),
                       lang=lambda: args.lang, strings=lambda: menu_strings(args.lang), forget=lambda: pretend.go("idle"), turn_off=quit_app)
    ov.away = lambda: True
    if args.tour:
        def tour():
            time.sleep(2)
            while True:
                for mode, seconds in TOUR:
                    pretend.go(mode)
                    time.sleep(seconds)
        threading.Thread(target=tour, daemon=True).start()
    if args.check:
        threading.Thread(target=check, args=(ov, pretend, args.check, quit_app), daemon=True).start()
    if args.seconds:
        threading.Timer(args.seconds, quit_app).start()
    print("  Диктум на экране. Правый клик по нему: меню.", flush=True)
    AppHelper.runConsoleEventLoop(installInterrupt=True)


if __name__ == "__main__":
    main()
