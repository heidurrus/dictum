"""The system-audio device on a Mac, against a fake Core Audio: the tap alone, the output device only as a fallback."""
import sys
import threading
import types

import numpy as np
import pytest

from core import macos_audio

OUTPUT, UID = 2, 3


class CoreAudio(types.ModuleType):
    """Enough of PyObjC's CoreAudio. `mic`: the output device has input streams; `refuse_alone`: no tap-only device."""

    def __init__(self, mic, refuse_alone=False):
        super().__init__("CoreAudio")
        self.mic, self.refuse_alone, self.made, self.gone, self.alive = mic, refuse_alone, [], [], []
        self.kAudioHardwarePropertyDefaultOutputDevice, self.kAudioDevicePropertyDeviceUID = OUTPUT, UID
        self.kAudioObjectSystemObject = 1
        desc = types.SimpleNamespace(setName_=lambda n: None, setPrivate_=lambda p: None,
                                     UUID=lambda: types.SimpleNamespace(UUIDString=lambda: "TAP"))
        alloc = types.SimpleNamespace(initStereoGlobalTapButExcludeProcesses_=lambda a: desc)
        self.CATapDescription = types.SimpleNamespace(alloc=lambda: alloc)

    def __getattr__(self, name):
        if name.startswith("k"):
            return name
        raise AttributeError(name)

    def AudioObjectPropertyAddress(self, selector, scope, element):
        return selector, scope

    def AudioObjectGetPropertyData(self, obj, addr, n, q, size, data):
        return 0, size, (7).to_bytes(size, "little")

    def AudioHardwareCreateProcessTap(self, desc, out):
        return 0, 50

    def AudioHardwareDestroyProcessTap(self, tap):
        self.gone.append(tap)

    def AudioHardwareCreateAggregateDevice(self, desc, out):
        alone = "kAudioAggregateDeviceSubDeviceListKey" not in desc
        if alone and self.refuse_alone:
            return -1, 0
        self.made.append(desc)
        self.alive.append((100 + len(self.made), 2 if alone else 2 + self.mic))
        return 0, self.alive[-1][0]

    def AudioHardwareDestroyAggregateDevice(self, device):
        self.gone.append(device)
        self.alive = [a for a in self.alive if a[0] != device]


@pytest.fixture()
def mac(monkeypatch):
    def use(**kw):
        ca = CoreAudio(**kw)
        opened = []

        class InputStream:
            def __init__(self, **options):
                opened.append(options)
                self.read_available = 10 ** 6

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def read(self, n):                        # every channel holds its own level: a microphone first, then the tap
                block = np.zeros((n, opened[-1]["channels"]), dtype=np.float32)
                block[:, :-2] = 0.9
                block[:, -2:] = 0.25
                return block, False

        sd = types.ModuleType("sounddevice")
        sd._terminate = sd._initialize = lambda: None
        sd.InputStream = InputStream
        sd.query_devices = lambda: [{"name": "Headset", "max_input_channels": 1, "default_samplerate": 16000.0}] + [
            {"name": macos_audio.DEVICE_NAME, "max_input_channels": channels, "default_samplerate": 16000.0}
            for _id, channels in ca.alive]
        objc = types.ModuleType("objc")
        objc.NULL, objc.objc_object = None, lambda c_void_p: "OUT"
        foundation = types.ModuleType("Foundation")
        foundation.NSArray = types.SimpleNamespace(array=lambda: [])
        for name, module in (("CoreAudio", ca), ("sounddevice", sd), ("objc", objc), ("Foundation", foundation)):
            monkeypatch.setitem(sys.modules, name, module)
        return ca, opened
    return use


def level(tap):
    chunks = tap(threading.Event())
    values = [next(chunks) for _ in range(3)][-1]
    chunks.close()
    return round(float(values.mean()) / 32767, 2)


def test_speakers_are_left_out_too(mac):
    ca, opened = mac(mic=False)
    tap = macos_audio.SystemAudioTap().open()
    assert len(ca.made) == 1
    assert not {"kAudioAggregateDeviceMainSubDeviceKey", "kAudioAggregateDeviceSubDeviceListKey"} & set(ca.made[0])
    assert level(tap) == 0.25 and opened[0]["channels"] == 2


def test_a_headset_is_left_out_so_its_microphone_is_not_opened(mac):
    ca, opened = mac(mic=True)
    tap = macos_audio.SystemAudioTap().open()
    assert len(ca.made) == 1
    assert not {"kAudioAggregateDeviceMainSubDeviceKey", "kAudioAggregateDeviceSubDeviceListKey"} & set(ca.made[0])
    assert level(tap) == 0.25 and opened[0]["channels"] == 2
    tap.close()
    assert ca.gone == [101, 50]


def test_when_the_tap_alone_fails_the_speakers_are_the_clock(mac):
    ca, opened = mac(mic=False, refuse_alone=True)
    tap = macos_audio.SystemAudioTap().open()
    assert [d["kAudioAggregateDeviceMainSubDeviceKey"] for d in ca.made] == ["OUT"]
    assert level(tap) == 0.25 and opened[0]["channels"] == 2


def test_when_the_tap_alone_fails_the_headset_is_used_but_its_microphone_is_not_recorded(mac):
    ca, opened = mac(mic=True, refuse_alone=True)
    tap = macos_audio.SystemAudioTap().open()
    assert len(ca.made) == 1 and opened == []
    assert level(tap) == 0.25                        # not the 0.9 of the microphone in front
    assert opened[0]["channels"] == 3
