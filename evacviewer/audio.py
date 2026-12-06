"""Original synthesized sound effects (numpy only) and the offline mix used for MP4 export.

All sounds are generated procedurally from fixed seeds, so they are original and reproducible.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100


def _lowpass_fast(x, a, passes=1):
    """One-pole low-pass y[t] = (1-a) y[t-1] + a x[t], vectorised in blocks small enough to stay finite."""
    import math
    blk = max(16, min(4096, int(200 / -math.log(1 - a))))
    y = np.asarray(x, dtype=np.float64)
    for _ in range(passes):
        out = np.empty_like(y)
        acc = 0.0
        for s in range(0, len(y), blk):
            seg = y[s:s + blk]
            n = len(seg)
            j = np.arange(n)
            k = (1 - a) ** (j + 1)
            c = np.cumsum(a * (1 - a) ** (-j) * seg)
            out[s:s + n] = k / (1 - a) * c + k * acc
            acc = out[s + n - 1]
        y = out
    return y


def _env(n, attack, release):
    e = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def _echo(x, delay, gain, taps=3):
    y = x.copy()
    d = int(delay * SR)
    for k in range(1, taps + 1):
        y[d * k:] += x[:-d * k] * gain ** k
    return y


def siren(dur=9.5):
    t = np.arange(int(dur * SR)) / SR
    period = 4.6
    ph = (t % period) / period
    f = 330 + 520 * np.where(ph < 0.55, np.sin(np.pi / 2 * ph / 0.55), np.cos(np.pi / 2 * (ph - 0.55) / 0.45)) ** 1.4
    phase = 2 * np.pi * np.cumsum(f) / SR
    x = 0.6 * np.sin(phase) + 0.25 * np.sin(2 * phase) + 0.12 * np.sin(3 * phase)
    x *= 1 + 0.05 * np.sin(2 * np.pi * 6 * t)
    x = _lowpass_fast(x, 0.18)                      # distance
    x = _echo(x, 0.23, 0.35, 3)
    return x * _env(len(x), 1.2, 2.0)


def boom(dur=4.0, seed=3):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    x = _lowpass_fast(noise, 0.02, passes=2) * 9
    x += 0.8 * np.sin(2 * np.pi * (38 + 20 * np.exp(-t * 3)) * t)
    x *= np.exp(-t * 1.6) * np.minimum(1, t / 0.03)
    return _echo(x, 0.31, 0.3, 4)


def crackle(dur=6.0, seed=5):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    x = _lowpass_fast(rng.standard_normal(n), 0.08) * 0.35
    pops = np.zeros(n)
    for _ in range(int(dur * 22)):
        i = rng.integers(0, n - 800)
        L = rng.integers(60, 600)
        pops[i:i + L] += rng.standard_normal(L) * np.exp(-np.arange(L) / (L / 4)) * rng.uniform(0.3, 1.0)
    x += pops * 0.6
    x += 0.15 * _lowpass_fast(rng.standard_normal(n), 0.01) * 6
    # make it loop smoothly
    f = int(0.25 * SR)
    x[:f] = x[:f] * np.linspace(0, 1, f) + x[-f:] * np.linspace(1, 0, f)
    return x[:-f]


def wind(dur=8.0, seed=9):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = _lowpass_fast(rng.standard_normal(n), 0.012, passes=2) * 10
    x *= 0.6 + 0.4 * np.sin(2 * np.pi * t / dur * 2) ** 2
    f = int(0.5 * SR)
    x[:f] = x[:f] * np.linspace(0, 1, f) + x[-f:] * np.linspace(1, 0, f)
    return x[:-f]


def drone(dur=14.0):
    t = np.arange(int(dur * SR)) / SR
    x = sum(a * np.sin(2 * np.pi * f * t + p) for a, f, p in ((0.5, 55.0, 0), (0.3, 82.4, 1.1), (0.18, 110.0, 2.0), (0.08, 164.8, .4)))
    x *= 0.7 + 0.3 * np.sin(2 * np.pi * t / 7.0)
    return x * _env(len(x), 3.0, 4.0)


def pad(dur=12.0):
    """Soft, slow major-seventh pad for the results scenes (loops cleanly: whole-number cycles)."""
    t = np.arange(int(dur * SR)) / SR
    notes = (146.83, 220.0, 277.18, 329.63)            # D3 A3 C#4 E4
    x = sum((0.5 / (k + 1)) * np.sin(2 * np.pi * (round(f * dur) / dur) * t) for k, f in enumerate(notes))
    x *= 0.75 + 0.25 * np.sin(2 * np.pi * t / dur * 2)
    return _lowpass_fast(x, 0.25)


SOUNDS = {"siren": siren, "boom": boom, "crackle": crackle, "wind": wind, "drone": drone, "pad": pad}


def _norm(x, peak=0.9):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def write_wav(path, x):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


def ensure_sounds(folder):
    """Generate the WAV files once (cached in assets/audio)."""
    folder = Path(folder)
    out = {}
    for name, fn in SOUNDS.items():
        p = folder / f"{name}.wav"
        if not p.exists():
            write_wav(p, _norm(fn()))
        out[name] = p
    return out


def _read_wav(p):
    with wave.open(str(p), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32767


def mix_cues(cues, duration, folder):
    """cues: list of dict(sound, start, end, gain, loop, fade_in, fade_out). Returns mono float array."""
    files = ensure_sounds(folder)
    out = np.zeros(int(duration * SR) + SR)
    for c in cues:
        src = _read_wav(files[c["sound"]])
        s0 = int(c["start"] * SR)
        length = int(((c.get("end") or (c["start"] + len(src) / SR)) - c["start"]) * SR)
        if c.get("loop"):
            reps = length // len(src) + 1
            seg = np.tile(src, reps)[:length]
        else:
            seg = src[:length]
        e = np.ones(len(seg))
        fi, fo = int(c.get("fade_in", 0) * SR), int(c.get("fade_out", 0) * SR)
        if fi:
            e[:fi] = np.linspace(0, 1, min(fi, len(e)))[: len(e[:fi])]
        if fo:
            e[-fo:] *= np.linspace(1, 0, min(fo, len(e)))[-len(e[-fo:]):]
        seg = seg * e * c.get("gain", 1.0)
        out[s0:s0 + len(seg)] += seg[: max(0, len(out) - s0)]
    out = out[: int(duration * SR)]
    peak = np.max(np.abs(out)) or 1
    return out / max(peak, 1.0) * 0.95 if peak > 0.95 else out
