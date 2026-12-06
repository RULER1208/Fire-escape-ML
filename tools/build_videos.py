#!/usr/bin/env python3
"""
Build both presentation videos from ONE render and ONE timeline.

    python tools/build_videos.py                          # NoVoice video + subtitles (draft timing)
    python tools/build_videos.py --voice-dir narration    # also the Narrated video; narration sets the timing

narration/ holds one WAV per subtitle line, named by line id (L01.wav, L02.wav, ...), recorded by a team
member reading story/script_v12.json word for word. The video is rendered once; both MP4s copy the same
video stream and differ only in their soundtrack.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "replays.json"))
    ap.add_argument("--record", default=str(ROOT / "data" / "story_record.json"))
    ap.add_argument("--results", default=str(ROOT / "data" / "results_v12.json"))
    ap.add_argument("--voice-dir")
    ap.add_argument("--out-dir", default=str(ROOT / "videos"))
    ap.add_argument("--case", default="0::combined", help="the record must be this case (M1 P5 Combined)")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--seconds", type=float, help="render only the first N seconds (layout check)")
    ap.add_argument("--script-only", action="store_true", help="write the subtitles + narrator sheet, render nothing")
    a = ap.parse_args()

    from evacviewer.record import load_record
    from evacviewer.script import build_timeline, write_srt
    from evacviewer.story import SCRIPT
    doc = json.loads(Path(a.data).read_text(encoding="utf-8"))
    rec = load_record(a.record, doc)
    results = json.loads(Path(a.results).read_text(encoding="utf-8"))
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    prefix = "M1_Combined_PartB" if rec["case"] == "0::combined" and rec["collection"] == "PartB-demo" else "TEST_FIXTURE_NOT_FOR_SUBMISSION"
    if rec["case"] != a.case:
        print(f"record is {rec['case']}, expected {a.case}: output will be named {prefix}_*")
    tl = build_timeline(SCRIPT, rec, results, voice_dir=a.voice_dir)
    missing = [ln["id"] for ln in tl["lines"] if not ln.get("voice")]
    if a.voice_dir and missing:
        sys.exit(f"narration incomplete: no WAV for {missing} in {a.voice_dir}")
    (out / f"{prefix}_timing.json").write_text(json.dumps(tl, indent=1, ensure_ascii=False), encoding="utf-8")
    write_srt(tl, out / f"{prefix}_subtitles_en.srt")
    sheet = [f"Narrator sheet - read each line word for word; save as <id>.wav in narration/  ({tl['status']})", ""]
    for ln in tl["lines"]:
        sheet.append(f"{ln['id']}.wav   [{ln['beat']}]\n    {ln['text']}\n")
    (out / f"{prefix}_narrator_sheet.txt").write_text("\n".join(sheet), encoding="utf-8")
    print(f"timeline: {tl['duration']:.1f}s ({tl['timing_source']}); subtitles + narrator sheet written to {out}")
    if a.script_only:
        return

    w, h = (int(v) for v in a.size.split("x"))
    args = SimpleNamespace(data=a.data, size=(w, h), fullscreen=False, msaa=4, scenario=None, method=None, tick=None, story=True,
                           story_delay=0.0, offscreen=True, story_only=True, results=a.results, record=a.record, collection=None)
    from evacviewer.app import build_app
    app = build_app(args)
    app.story_timing = tl
    app.start_story()
    from evacviewer import export as ex
    from evacviewer.audio import write_wav, mix_cues
    silent = out / f"_{prefix}_video_only.mp4"
    n, dur = ex.render_video(app, silent, fps=a.fps, seconds=a.seconds)
    bed = ex.normalise(mix_cues(app.story.cues, dur, ROOT / "assets" / "audio"))
    write_wav(out / "_bed.wav", bed)
    nov = out / f"{prefix}_NoVoice_1080p.mp4"
    ex.mux(silent, out / "_bed.wav", nov)
    print("wrote", nov)
    if a.voice_dir:
        voice = ex.voice_track(tl, dur)
        mixdown = ex.normalise(ex.duck(bed, voice) + voice)
        write_wav(out / "_narrated.wav", mixdown)
        nar = out / f"{prefix}_Narrated_1080p.mp4"
        ex.mux(silent, out / "_narrated.wav", nar)
        print("wrote", nar)
    else:
        print("No --voice-dir: the Narrated video needs the team's recorded narration (one WAV per line id).")
    for f in ("_bed.wav", "_narrated.wav"):
        (out / f).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
