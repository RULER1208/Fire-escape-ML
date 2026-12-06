"""Fixed-rate capture of Story Mode: render the picture ONCE, then mux two soundtracks onto the identical video.

    NoVoice  = music + sound effects (bed)
    Narrated = the same bed, lowered while the narrator speaks, + the team's recorded voice lines

Frame k is rendered at story time k / fps, so the output never depends on how fast this machine renders.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

from .audio import SR, _lowpass_fast, mix_cues, write_wav


def ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        sys.exit("ffmpeg not found: install it or `pip install imageio-ffmpeg`")


def render_video(app, out_path, fps=30, crf=18, preset="veryfast", seconds=None, log=print):
    story = app.story
    w, h = app.win.getXSize(), app.win.getYSize()
    dur = story.duration if seconds is None else min(seconds, story.duration)
    n = int(round(dur * fps))
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
           "-vf", "vflip", "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p", "-an", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    for k in range(n):
        story.render_at(k / fps)
        app.graphicsEngine.renderFrame()
        proc.stdin.write(memoryview(app.win.getScreenshot().getRamImageAs("RGB")))
        if k % (fps * 10) == 0:
            log(f"  frame {k}/{n}  story {k / fps:6.1f}s  ({time.time() - t0:.0f}s elapsed)")
    proc.stdin.close()
    proc.wait()
    return n, dur


def _read_wav_mono(p):
    with wave.open(str(p), "rb") as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    dt = {1: np.uint8, 2: "<i2", 4: "<i4"}[sw]
    x = np.frombuffer(raw, dtype=dt).astype(np.float64)
    x = (x - 128) / 128 if sw == 1 else x / float(2 ** (8 * sw - 1))
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != SR:                                   # simple linear resample
        idx = np.arange(0, len(x), sr / SR)
        x = np.interp(idx, np.arange(len(x)), x)
    return x


def voice_track(timeline, duration):
    out = np.zeros(int(duration * SR) + SR)
    for ln in timeline["lines"]:
        if ln.get("voice"):
            v = _read_wav_mono(ln["voice"])
            s = int(ln["start"] * SR)
            out[s:s + len(v)] += v[: max(0, len(out) - s)]
    return out[: int(duration * SR)]


def duck(bed, voice, depth=0.6):
    """Lower the bed under the voice (envelope follower, ~60 ms attack, ~400 ms release)."""
    env = np.abs(voice)
    env = _lowpass_fast(env, 1 - np.exp(-1 / (0.06 * SR)))
    env = np.clip(env / (np.percentile(env[env > 1e-4], 90) if np.any(env > 1e-4) else 1), 0, 1)
    env = _lowpass_fast(env, 1 - np.exp(-1 / (0.4 * SR)))
    gain = 1 - depth * np.clip(env * 1.5, 0, 1)
    return bed * gain


def mux(video, wav, out_path):
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(video), "-i", str(wav), "-map", "0:v", "-map", "1:a",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_path)]
    subprocess.run(cmd, check=True)


def normalise(x, peak=0.95):
    m = np.max(np.abs(x)) or 1
    return x / m * peak if m > peak else x
