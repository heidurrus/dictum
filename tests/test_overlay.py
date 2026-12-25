"""Диктум on the screen (6.2, core/overlay.py): where he sits, what is clicked, what he shows. AppKit is replaced by a fake."""
import json

import numpy as np
import pytest

from core import hotkeys, overlay, settings
from core.overlay import STAND, Overlay, Perch, Screen, Win, hit
from core.recorder import DualChannelRecorder, level_of

SCREEN = Screen(0, 0, 1440, 900, 25)
FLOOR = 900 - STAND
CALL = Win(1, 100, 300, 800, 470)
NOTES = Win(2, 700, 240, 600, 500)


def settle(p, windows, screens=(SCREEN,), steps=240, dt=1 / 60):
    for _ in range(steps):
        p.step(dt, list(windows), list(screens))
    return p


def appear(*windows, screens=(SCREEN,)):
    p = Perch()
    p.appear(list(windows), list(screens))
    return p


# ── where he sits ──

def test_sits_on_the_front_window():
    p = appear(CALL, NOTES)
    assert (p.kind, p.window, p.y) == ("ledge", 1, 300)
    assert 100 < p.x < 900


@pytest.mark.parametrize("windows", [[], [Win(1, 0, 25, 1440, 800)], [Win(1, 100, 120, 800, 600)]])
def test_stands_on_the_floor_when_there_is_no_room_above(windows):
    p = appear(*windows)
    assert p.kind == "floor" and p.y == FLOOR and 0 < p.x < 1440


def test_hides_behind_the_edge_of_a_full_screen_app():
    p = appear(Win(1, 0, 0, 1440, 900))
    assert p.kind == "peek" and p.y == 900
    settle(p, [CALL])                                   # it left the full screen: he stands up where he was
    assert p.kind == "floor" and p.y == FLOOR


def test_follows_the_window_he_sits_on():
    p = appear(CALL)
    dx = p.x - CALL.x
    settle(p, [CALL._replace(x=300, y=420)])
    assert (p.kind, p.x, p.y) == ("ledge", 300 + dx, 420)
    assert not p.moving and p.lean == 0


def test_falls_when_the_window_is_closed_and_lands_on_the_one_below():
    low = Win(3, 60, 600, 900, 250)
    p = appear(CALL, low)
    p.step(1 / 60, [low], [SCREEN])
    assert p.kind == "ledge"                            # not at once: a window may only flicker
    kinds = set()
    for _ in range(240):
        p.step(1 / 60, [low], [SCREEN])
        kinds.add(p.kind)
    assert "air" in kinds
    assert (p.kind, p.window, p.y) == ("ledge", 3, 600)
    settle(p, [])
    assert p.kind == "floor" and p.y == FLOOR


def test_falls_when_another_window_covers_the_edge():
    p = appear(CALL)
    settle(p, [Win(9, 0, 200, 1200, 400), CALL])
    assert p.kind == "floor"


def test_dropped_near_an_edge_he_sits_on_it():
    p = appear(CALL)
    p.grab()
    assert p.step(1 / 60, [CALL], [SCREEN]) and p.kind == "air"
    p.drag(500, 330)                                    # let go a little below the edge: still that edge
    p.drop()
    settle(p, [CALL])
    assert (p.kind, p.x, p.y) == ("ledge", 500, 300)
    p.grab(); p.drag(500, 420); p.drop()                # well below it: down to the floor, in front of the window
    settle(p, [CALL])
    assert p.kind == "floor" and p.x == 500


def test_stays_on_the_screen_and_on_a_second_one():
    left = Screen(-1920, -100, 1920, 1080, -75)
    p = appear()
    p.grab(); p.drag(5000, 100); p.drop()
    settle(p, [], [SCREEN, left])
    assert p.x == 1440 - overlay.HALF
    p.grab(); p.drag(-900, 0); p.drop()
    settle(p, [], [SCREEN, left])
    assert p.y == 980 - STAND and p.x == -900


def test_appears_on_the_display_of_the_front_window():
    above = Screen(-587, -1440, 2560, 1440, -1410)      # stacked: its lower edge is the main display's upper one
    p = appear(Win(1, -587, -1410, 2560, 1320), screens=(SCREEN, above))
    settle(p, [], [SCREEN, above])
    assert p.kind == "floor" and p.y == -STAND
    p = appear(Win(1, -587, -1440, 2560, 1440), screens=(SCREEN, above))
    settle(p, [Win(1, -587, -1440, 2560, 1440)], [SCREEN, above])
    assert p.kind == "peek" and p.y == 0


def test_comes_back_where_he_was():
    p = appear(CALL)
    p.grab(); p.drag(600, 290); p.drop()
    settle(p, [CALL])
    p.appear([CALL._replace(y=350)], [SCREEN])
    assert (p.kind, p.x, p.y) == ("ledge", 600, 350)


def test_the_plate_turns_to_the_side_with_room():
    p = appear()
    p.x = 300
    assert p.side([SCREEN]) == "right"
    p.x = 1350
    assert p.side([SCREEN]) == "left"


def test_hit_takes_the_first_shape():
    shapes = [{"id": "stop", "x": 10, "y": 10, "w": 20, "h": 20}, {"id": "plate", "x": 0, "y": 0, "w": 100, "h": 40},
              {"id": "button", "x": 200, "y": 0, "w": 40, "h": 40, "round": True}]
    assert hit(shapes, 15, 15) == "stop"
    assert hit(shapes, 50, 20) == "plate"
    assert hit(shapes, 220, 20) == "button"
    assert hit(shapes, 202, 2) is None                  # the corner of a round one
    assert hit(shapes, 150, 20) is None


# ── the controller ──

class FakePanel:
    def __init__(self):
        self.at, self.shown, self.through, self.calls = None, False, None, []
        self.mouse = (0, 0)
        self.wins, self.scr = [CALL], [SCREEN]

    def show(self): self.shown = True
    def hide(self): self.shown = False
    def move(self, x, y): self.at = (x, y)
    def js(self, code): self.calls.append(code)
    def set_through(self, on): self.through = on
    def pointer(self): return self.mouse
    def screens(self): return self.scr
    def windows(self): return self.wins


SHAPES = [{"id": "pause", "x": 600, "y": 166, "w": 36, "h": 36}, {"id": "stop", "x": 642, "y": 166, "w": 36, "h": 36},
          {"id": "plate", "x": 525, "y": 160, "w": 254, "h": 48}, {"id": "button", "x": 421, "y": 161, "w": 36, "h": 36, "round": True},
          {"id": "body", "x": 386, "y": 80, "w": 107, "h": 138}]


@pytest.fixture()
def ov():
    class World:
        away, state, time = False, {"mode": "idle"}, 0.0
    w = World()
    w.told, w.forward, w.forgotten, w.off = [], [], [], []
    p = FakePanel()
    o = Overlay(p, lambda: w.away, lambda a, **d: w.told.append((a, d)), lambda a, **d: w.forward.append((a, d)),
                forget=lambda: w.forgotten.append(1), turn_off=lambda: w.off.append(1), lang=lambda: "ru",
                spawn=lambda fn: fn(), clock=lambda: w.time, state_source=lambda: w.state)

    def tick(n=1, dt=1 / 60):
        for _ in range(n):
            w.time += dt
            wait = o.tick()
        return wait
    o.w, o.p, o.go = w, p, tick
    o.on_message({"type": "ready"})
    return o


def up(ov, mode="rec", **state):
    ov.w.away, ov.w.state = True, {"mode": mode, **state}
    ov.go()
    ov.on_message({"type": "shapes", "shapes": SHAPES})
    return ov


def click(ov, x, y, clicks=1):
    ov.p.mouse = (ov.p.at[0] + x, ov.p.at[1] + y)
    ov.mouse_down(x, y)
    ov.mouse_up(x, y, clicks)


def test_appears_when_the_window_is_minimised_and_leaves_when_it_is_back(ov):
    assert ov.go() == .4 and not ov.p.shown
    up(ov)
    assert ov.p.shown and ov.visible
    assert any("overlay.push" in c and '"rec"' in c and '"ru"' in c for c in ov.p.calls)
    ov.w.away = False
    ov.go()
    assert not ov.p.shown and ov.w.forgotten == [1]


def test_stays_away_until_the_app_has_started(ov):
    ov.w.away, ov.w.state = True, None
    ov.go()
    assert not ov.p.shown


def test_clicks_go_through_beside_him(ov):
    up(ov)
    ov.p.mouse = (ov.p.at[0] + 20, ov.p.at[1] + 20)
    ov.go()
    assert ov.p.through is True
    ov.p.mouse = (ov.p.at[0] + 615, ov.p.at[1] + 180)
    ov.go()
    assert ov.p.through is False
    assert '"pause"' in [c for c in ov.p.calls if "pointer" in c][-1]


def test_buttons_tell_the_page(ov):
    up(ov)
    click(ov, 615, 180)
    click(ov, 660, 180)
    assert ov.w.told == [("pause", {}), ("record_stop", {})]
    ov.p.mouse = (ov.p.at[0] + 615, ov.p.at[1] + 180)       # pressed on one, let go elsewhere: nothing
    ov.mouse_down(615, 180)
    ov.mouse_up(30, 30)
    assert len(ov.w.told) == 2


@pytest.mark.parametrize("state, told, forward", [
    ({"mode": "idle"}, ("record_quiet", {}), None),
    ({"mode": "rec"}, ("record_stop", {}), None),
    ({"mode": "pause"}, ("resume", {}), None),
    ({"mode": "quiet"}, ("keep", {}), None),
    ({"mode": "whisper"}, ("whisper_stop", {}), None),
    ({"mode": "caught"}, ("whisper_save", {}), None),
    ({"mode": "done", "source_id": "m1"}, None, ("open_meeting", {"id": "m1"})),
    ({"mode": "work", "job": "j"}, None, None),
])
def test_the_red_button_does_the_obvious_thing(ov, state, told, forward):
    up(ov, **state)
    click(ov, 439, 179)
    assert ov.w.told == ([told] if told else [])
    assert ov.w.forward == ([forward] if forward else [])


def test_cancel_names_the_job(ov):
    up(ov, "work", job="j7")
    ov.act("cancel_job")
    assert ov.w.told == [("cancel_job", {"job": "j7"})]


def test_a_click_pokes_him_and_a_double_click_opens_dictum(ov):
    up(ov)
    click(ov, 440, 100)
    assert "poke" in ov.p.calls[-1] and not ov.w.forward
    click(ov, 440, 100, clicks=2)
    assert ov.w.forward == [(None, {})]


def test_dragged_he_goes_where_he_is_dropped_and_nothing_is_clicked(ov):
    up(ov)
    x0, y0 = ov.p.at
    ov.p.mouse = (x0 + 439, y0 + 179)                       # even by the button
    ov.mouse_down(439, 179)
    ov.p.mouse = (x0 + 441, y0 + 179)
    ov.mouse_dragged()
    assert ov.p.at == (x0, y0)                              # a shaky click is not a drag
    ov.p.mouse = (x0 + 639, y0 + 159)
    ov.mouse_dragged()
    assert ov.p.at == (x0 + 200, y0 - 20) and ov.perch.kind == "air"
    ov.mouse_up(439, 179)
    ov.go(120)
    assert ov.perch.kind == "ledge" and ov.p.at == (x0 + 200, y0)
    assert ov.w.told == []


def test_hidden_until_next_time(ov):
    up(ov)
    ov.act("ov_hide")
    ov.go(5)
    assert not ov.p.shown
    ov.w.away = False
    ov.go()
    ov.w.away = True
    ov.go()
    assert ov.p.shown


def test_turned_off(ov):
    up(ov)
    ov.act("ov_off")
    ov.go()
    assert not ov.p.shown and ov.w.off == [1]


def test_nothing_is_pushed_twice(ov):
    up(ov, elapsed=5)
    n = len(ov.p.calls)
    ov.push({"mode": "rec", "elapsed": 5})
    assert len(ov.p.calls) == n
    ov.push({"mode": "rec", "elapsed": 6})
    assert len(ov.p.calls) == n + 1


def test_a_panel_that_failed_to_open_is_tried_again(ov):
    show, ov.p.show = ov.p.show, lambda: 1 / 0
    ov.w.away = True
    with pytest.raises(ZeroDivisionError):
        ov.go()
    assert not ov.visible
    ov.p.show = show
    ov.go()
    assert ov.visible and ov.p.shown


def test_a_failure_does_not_stop_the_clock(ov):
    waits = []
    ov.call_later = lambda delay, fn: waits.append(delay)
    ov.away = lambda: 1 / 0
    ov.run()
    assert waits == [2.0]


# ── hot keys while he is there ──

def test_hot_keys_leave_the_window_minimised_while_he_is_there(monkeypatch):
    calls = []

    class Window:
        def restore(self): calls.append("restore")
        def show(self): calls.append("show")
        def evaluate_js(self, js): calls.append(js)
    monkeypatch.setattr(hotkeys, "_activate", lambda: None)
    ctl = hotkeys.Controller(Window(), lambda fn, *a: fn(*a), backend=object(), menubar=object(), spawn=lambda fn: fn())
    ctl.overlay = type("O", (), {"visible": True})()
    ctl.on_action("whisper")
    assert len(calls) == 1 and "whisper_quiet" in calls[0]
    ctl.overlay.visible = False
    ctl.on_action("whisper")
    assert calls[1:3] == ["restore", "show"] and '"whisper"' in calls[3]


def test_page_js_carries_details():
    js = hotkeys.page_js("open_meeting", id="it's \"m\"")
    detail = json.loads(js[js.index("{detail: ") + 9:js.rindex("})")])
    assert detail == {"action": "open_meeting", "id": "it's \"m\""}


# ── levels ──

def test_level_of():
    assert level_of(np.zeros(1600, dtype=np.int16)) == 0
    assert level_of(np.zeros(0, dtype=np.int16)) == 0
    quiet, loud = (level_of((np.sin(np.arange(1600) / 5) * a).astype(np.int16)) for a in (300, 12000))
    assert 0 < quiet < loud <= 1


def test_recorder_levels_and_a_dead_microphone(tmp_path):
    import threading
    done = threading.Event()

    def dead(stop):
        for _ in range(3):
            yield np.zeros(16000, dtype=np.int16)
        done.set()
        stop.wait(5)

    def talking(stop):
        for _ in range(3):
            yield (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16)
        done.wait(5)
        stop.wait(5)
    r = DualChannelRecorder(str(tmp_path), {"mic": dead, "sys": talking})
    r.start()
    assert done.wait(5)
    import time
    for _ in range(100):
        lv = r.levels()
        if lv["sys"]["level"] and lv["mic"]["silent"] == 3:
            break
        time.sleep(.01)
    r.stop()
    assert lv["mic"] == {"level": 0.0, "silent": 3.0, "error": None}
    assert lv["sys"]["level"] > .5 and lv["sys"]["silent"] == 0


# ── what he shows ──

class Rec:
    recording, paused = True, False

    def __init__(self, mic_silent=0, mic_error=None):
        self.m = {"mic": {"level": .4, "silent": mic_silent, "error": mic_error}, "sys": {"level": .7, "silent": 0, "error": None}}

    def levels(self): return self.m
    def status(self): return {"elapsed": 75.4}


@pytest.fixture()
def am(app_module, monkeypatch):
    monkeypatch.setattr(app_module, "_recorder", None)
    monkeypatch.setitem(app_module._session, "silence", None)
    monkeypatch.setitem(app_module._session, "finishing", False)
    monkeypatch.setattr(app_module, "_whisper", {"capture": None, "opts": None, "lang": "ru"})
    monkeypatch.setattr(app_module.jobs, "active", lambda: [])
    app_module.overlay_forget()
    yield app_module
    app_module.overlay_forget()


def test_state_of_a_recording(am, monkeypatch):
    assert am.overlay_state() == {"mode": "idle"}
    monkeypatch.setattr(am, "_recorder", Rec())
    st = am.overlay_state()
    assert (st["mode"], st["elapsed"], st["mic"], st["sys"], st["mic_quiet"], st["mic_error"]) == ("rec", 75, .4, .7, False, False)
    monkeypatch.setattr(am, "_recorder", Rec(mic_silent=61))
    assert am.overlay_state()["mic_quiet"] is True
    monkeypatch.setattr(am, "_recorder", Rec(mic_silent=61, mic_error="unplugged"))
    st = am.overlay_state()
    assert st["mic_error"] is True and st["mic_quiet"] is False
    monkeypatch.setitem(am._session, "silence", type("W", (), {"silent": 190.0, "limit": 600})())
    st = am.overlay_state()
    assert st["mode"] == "quiet" and st["left"] == 410
    am._recorder.paused = True
    assert am.overlay_state()["mode"] == "pause"


def test_state_after_the_recording(am, monkeypatch):
    am._session["finishing"] = True
    assert am.overlay_state() == {"mode": "work", "progress": 0}
    am._session["finishing"] = False
    monkeypatch.setattr(am.jobs, "active", lambda: [{"id": "d", "kind": "data_move"}, {"id": "j", "kind": "transcribe", "progress": 42}])
    assert am.overlay_state() == {"mode": "work", "progress": 42, "job": "j", "what": "transcribe"}
    monkeypatch.setattr(am.jobs, "active", lambda: [])
    am._overlay_news.update(mode="done", source_id="m1")
    assert am.overlay_state() == {"mode": "done", "source_id": "m1"}
    am.overlay_forget()
    assert am.overlay_state() == {"mode": "idle"}


def test_state_of_a_whisper(am, client):
    class Cap:
        id, recording, finished, result = "w1", True, None, None
        audio_file = "w1/mic.wav"
        words = type("W", (), {"text": "позвонить"})()
    cap = Cap()
    am._whisper["capture"] = cap
    assert am.overlay_state() == {"mode": "whisper", "text": "позвонить"}
    cap.recording, cap.result = False, {"mic": "/x/mic.wav"}
    assert am.overlay_state() == {"mode": "parse"}
    cap.finished = {"items": [{"kind": "task", "title": "Позвонить", "text": "", "due_at": 1.0, "project_id": "p"}]}
    assert am.overlay_state() == {"mode": "caught", "items": [{"kind": "task", "title": "Позвонить", "text": "", "due_at": 1.0}]}
    assert client.post("/api/whispers/record/dismiss").status_code == 200
    assert am.overlay_state() == {"mode": "idle"}


def test_overlay_setting_round_trips(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "settings_file", lambda: str(tmp_path / "settings.json"))
    assert client.get("/settings").get_json()["overlay"] is True
    assert client.post("/settings", json={"overlay": False}).get_json()["overlay"] is False


def test_the_built_page_is_there():
    import os
    root = os.path.join(hotkeys.ROOT, "static", "app")
    with open(os.path.join(root, "overlay.html"), encoding="utf-8") as f:
        page = f.read()
    names = [p.split('"')[0] for p in page.split("/static/app/")[1:]]
    assert names and all(os.path.exists(os.path.join(root, n)) for n in names)


def test_the_numbers_match_the_page():
    import os
    import re
    with open(os.path.join(hotkeys.ROOT, "frontend", "src", "overlay", "robot.js"), encoding="utf-8") as f:
        box = re.search(r"BOX = \{ w: (\d+), h: (\d+), seat: (\d+), feet: (\d+) \}", f.read())
    assert tuple(map(int, box.groups())) == (overlay.BOX_W, overlay.BOX_H, overlay.SEAT, overlay.FEET)
