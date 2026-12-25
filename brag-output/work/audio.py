"""The soundtrack for the Dictum launch video: one piece at 120 BPM in A minor, effects written into it.
Every event sits on the beat grid counted from frame 0 (a beat = 0.5 s, a bar = 2 s). Writes music.wav (48 kHz, stereo)."""
import sys
import wave

import numpy as np

SR, DUR, BEAT = 48000, 20.0, 0.5
N = int(SR * DUR)
rng = np.random.default_rng(3)
t_all = np.arange(N) / SR


def hz(note):                                   # "A4" → 440, sharps only
    names = {"C": -9, "C#": -8, "D": -7, "D#": -6, "E": -5, "F": -4, "F#": -3, "G": -2, "G#": -1, "A": 0, "A#": 1, "B": 2}
    return 440.0 * 2 ** ((names[note[:-1]] + 12 * (int(note[-1]) - 4)) / 12)



def env(n, attack, decay, sustain=0.0, release=None):
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(attack, 1e-4)) * (sustain + (1 - sustain) * np.exp(-t / decay))
    if release:
        e *= np.clip((n / SR - t) / release, 0, 1)
    return e


L = np.zeros(N); R = np.zeros(N)
bus_verb = np.zeros(N)                          # what goes into the reverb (mono send)


def add(sig, at, gain=1.0, pan=0.0, verb=0.0):
    i = int(round(at * SR))
    if i >= N:
        return
    sig = sig[: N - i] * gain
    L[i:i + len(sig)] += sig * np.sqrt(0.5 * (1 - pan))
    R[i:i + len(sig)] += sig * np.sqrt(0.5 * (1 + pan))
    bus_verb[i:i + len(sig)] += sig * verb


# ── instruments ──────────────────────────────────────────────────────────────
def kick(len_s=0.42):
    n = int(SR * len_s); t = np.arange(n) / SR
    f = 55 + 95 * np.exp(-t / 0.04)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.11)
    click = rng.standard_normal(n) * np.exp(-t / 0.003) * 0.15
    return np.tanh(1.6 * (body + click)) * 0.9


def hat(len_s=0.06, bright=1.0):
    n = int(SR * len_s); x = rng.standard_normal(n)
    x = np.diff(np.diff(x, prepend=0), prepend=0)               # crude high-pass
    return x * np.exp(-np.arange(n) / SR / (0.012 * bright)) * 0.12


def clap():
    n = int(SR * 0.25); t = np.arange(n) / SR; x = rng.standard_normal(n)
    x = np.diff(x, prepend=0)
    e = np.exp(-t / 0.06) * (1 + 0.6 * (np.sin(2 * np.pi * 90 * t) > 0) * (t < 0.03))
    return x * e * 0.16


def pluck(freq, len_s=0.35, bright=0.25):
    n = int(SR * len_s); t = np.arange(n) / SR
    tri = 2 / np.pi * np.arcsin(np.sin(2 * np.pi * freq * t))
    s = (np.sin(2 * np.pi * freq * t) + 0.45 * np.sin(4 * np.pi * freq * t) + 0.2 * np.sin(6 * np.pi * freq * t)) * (1 - bright) + tri * bright
    return s * env(n, 0.003, 0.11) * 0.45


def bass(freq, len_s=0.24):
    n = int(SR * len_s); t = np.arange(n) / SR
    s = np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t / 0.08)
    return np.tanh(2.2 * s) * env(n, 0.004, 0.12, 0.35, 0.03) * 0.5


def pad(freqs, len_s):
    n = int(SR * len_s); t = np.arange(n) / SR
    s = np.zeros(n)
    for f in freqs:
        for d in (-0.07, 0.0, 0.07):                             # three detuned voices
            ph = rng.uniform(0, 2 * np.pi)
            s += (2 * ((f * (1 + d / 100) * t + ph / (2 * np.pi)) % 1) - 1) * 0.33
    s = np.convolve(s, np.ones(10) / 10, mode="same")            # soften the saw, keep its body
    e = np.minimum(1, t / 0.35) * np.clip((len_s - t) / 0.4, 0, 1)
    return s * e / len(freqs) * 0.35


def swell(len_s=0.4):                           # soft air into a cut
    n = int(SR * len_s); t = np.arange(n) / SR
    x = np.convolve(rng.standard_normal(n), np.ones(40) / 40, mode="same")
    return x * (t / len_s) ** 2 * 0.5


# ── the piece ────────────────────────────────────────────────────────────────
CHORDS = [  # per bar (2 s): pad voicing, bass root, arp notes
    (["A3", "C4", "E4"], "A1", ["A4", "C5", "E5", "A5"]),
    (["F3", "A3", "C4"], "F1", ["F4", "A4", "C5", "F5"]),
    (["E3", "G3", "C4"], "C2", ["C5", "E5", "G5", "C5"]),
    (["D3", "G3", "B3"], "G1", ["G4", "B4", "D5", "G5"]),
] * 3

for bar in range(9):                             # 0–18 s
    voicing, root, arp = CHORDS[bar]
    add(pad([hz(n) for n in voicing], 2.05), bar * 2.0, gain=2.1 if bar < 2 else 1.5, pan=0, verb=0.35)

# power-on at 0: a low A swelling up, and the REC blip on each beat of the hook
n = int(SR * 1.2); tt = np.arange(n) / SR
add(np.sin(2 * np.pi * hz("A1") * tt) * np.minimum(1, tt / 0.05) * np.exp(-tt / 0.5) * 0.5, 0.0)
for k in range(6):
    add(pluck(hz("A5"), 0.12, 0.1), k * BEAT, gain=0.18, pan=-0.3, verb=0.3)
# the headline's words land on eighths: A4 C5 E5 A5
for k, note in enumerate(["A4", "C5", "E5", "A5"]):
    add(pluck(hz(note), 0.5, 0.2), 0.5 + 0.25 * k, gain=0.6, pan=-0.2 + 0.13 * k, verb=0.45)
    add(pluck(hz(note) * 2, 0.4, 0.3), 0.5 + 0.25 * k, gain=0.2, pan=0.2 - 0.13 * k, verb=0.5)

# hats: the clock, eighths from 0 to 18
for k in range(int(18 / 0.25)):
    at = k * 0.25
    off = k % 2 == 1
    add(hat(0.05 if off else 0.03), at, gain=(0.55 if off else 0.3) * (0.85 if at < 3 else 1.0), pan=0.25)

# kick and bass from 3.0 (a beat), to 17.5
for k in range(int((18 - 3) / BEAT)):
    at = 3 + k * BEAT
    add(kick(), at, gain=0.7)
for k in range(int((18 - 3) / 0.25)):
    at = 3 + k * 0.25
    root = CHORDS[int(at // 2)][1]
    add(bass(hz(root) * (4 if k % 4 == 3 else 2)), at, gain=0.6)

# claps on 2 and 4 from 7.5
for k in range(int((18 - 7.5) / 1.0)):
    add(clap(), 7.5 + k * 1.0, gain=0.9, pan=0.05, verb=0.25)

# the transcript lines landing in scene 2: soft notes on the off-beats (3.25 + 0.5 i)
for i, note in enumerate(["E5", "C5", "A4", "C5", "E5", "G5", "E5"]):
    add(pluck(hz(note), 0.3, 0.15), 3.25 + 0.5 * i, gain=0.22, pan=0.35, verb=0.4)

# arp from 7.0: eighths through the chord, with a dotted-eighth echo
for k in range(int((18 - 7) / 0.25)):
    at = 7 + k * 0.25
    arp = CHORDS[int(at // 2)][2]
    note = arp[k % 4]
    for echo in range(3):
        add(pluck(hz(note), 0.3, 0.3), at + echo * 0.375, gain=0.42 * 0.35 ** echo, pan=(-0.4, 0.4, -0.2)[echo], verb=0.3)
    add(pluck(hz(note) * 2, 0.2, 0.4), at, gain=0.14, pan=0.5, verb=0.35)              # a shimmer an octave up

# a rise into the first kick at 3.0: air opening up over the last bar of the hook
n = int(SR * 1.5); tt = np.arange(n) / SR
air = np.diff(rng.standard_normal(n), prepend=0)
add(air * (tt / 1.5) ** 2.5 * 0.12, 1.5, pan=0.0, verb=0.3)

# effects in the key, under the music
for cut in (3.0, 7.5, 9.5, 13.0, 16.0, 18.0):
    add(swell(0.35), cut - 0.35, gain=0.25, verb=0.2)
add(pluck(hz("E6"), 0.06, 0.5), 12.0, gain=0.25, pan=0.3)                  # the cursor clicks Actions
add(pluck(hz("E6"), 0.06, 0.5), 17.0, gain=0.25, pan=0.3)                  # … and Connect
n = int(SR * 0.12); tt = np.arange(n) / SR                                 # the ⌥ Space key cap
add((np.sin(2 * np.pi * hz("A3") * tt) * 0.7 + rng.standard_normal(n) * 0.15 * np.exp(-tt / 0.004)) * np.exp(-tt / 0.03), 13.25, gain=0.45)
add(pluck(hz("A5"), 0.4, 0.2), 15.0, gain=0.3, pan=0.3, verb=0.5)          # the reminder lands
add(pluck(hz("E5"), 0.3, 0.2), 15.25, gain=0.22, pan=0.3, verb=0.5)

# the end: drums stop, an A minor add9 rings out from 18.0
final = np.zeros(int(SR * 2.0))
for note in ("A2", "E3", "A3", "C4", "E4", "B4"):
    tt = np.arange(len(final)) / SR
    final += (np.sin(2 * np.pi * hz(note) * tt) + 0.25 * np.sin(4 * np.pi * hz(note) * tt)) * np.exp(-tt / 0.9)
final *= np.minimum(1, np.arange(len(final)) / SR / 0.01) / 6
add(final, 18.0, gain=0.9, verb=0.6)
add(kick(0.6), 18.0, gain=0.8)
n = int(SR * 1.8); tt = np.arange(n) / SR                                  # a soft cymbal
add(np.diff(rng.standard_normal(n), prepend=0) * np.exp(-tt / 0.6) * 0.06, 18.0, pan=0.1, verb=0.3)

# ── reverb: a decaying-noise impulse, one send ───────────────────────────────
ir_n = int(SR * 1.6); ti = np.arange(ir_n) / SR
irL = rng.standard_normal(ir_n) * np.exp(-ti / 0.45); irR = rng.standard_normal(ir_n) * np.exp(-ti / 0.45)
irL[: int(SR * 0.012)] = 0; irR[: int(SR * 0.012)] = 0
irL /= np.sqrt(np.sum(irL ** 2)); irR /= np.sqrt(np.sum(irR ** 2))
size = 1 << int(np.ceil(np.log2(N + ir_n)))
send = np.fft.rfft(bus_verb, size)
L += np.fft.irfft(send * np.fft.rfft(irL, size), size)[:N] * 0.22
R += np.fft.irfft(send * np.fft.rfft(irR, size), size)[:N] * 0.22

# ── master: tame the lows, glue, a gentle tail, a peak at −1 dBFS ────────────
mix = np.stack([L, R])
mix -= np.mean(mix, axis=1, keepdims=True)
mix = np.tanh(mix * 1.15) / np.tanh(1.15)
fade = np.clip((DUR - t_all) / 0.6, 0, 1)
mix *= fade
mix *= 10 ** (-2.5 / 20) / np.max(np.abs(mix))          # sample peak −2.5 dBFS: true peak stays under −1
out = (mix.T * 32767).astype(np.int16)
with wave.open(sys.argv[1] if len(sys.argv) > 1 else "music.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(out.tobytes())
print("rms dBFS", round(20 * np.log10(np.sqrt(np.mean(mix ** 2))), 1))
