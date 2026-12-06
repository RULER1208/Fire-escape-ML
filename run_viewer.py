#!/usr/bin/env python3
"""
Smoke-aware evacuation replay viewer (Panda3D, Python only).

    python run_viewer.py                      interactive comparison viewer
    python run_viewer.py --story              Story Mode only (for OBS recording)
    python tools/build_videos.py              render the two presentation MP4s (see README)
    python run_viewer.py --screenshot shot.png --scenario 1::multiple_fires --tick 20   still image
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def parse_size(s):
    w, h = s.lower().split("x")
    return int(w), int(h)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Panda3D replay viewer for the V10 evacuation notebook")
    ap.add_argument("--data", default=str(ROOT / "data" / "replays.json"))
    ap.add_argument("--size", type=parse_size, default=(1600, 900), help="window size, e.g. 1920x1080")
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--msaa", type=int, default=4)
    ap.add_argument("--scenario", help="scenario to open: id, case (e.g. 1::multiple_fires) or label")
    ap.add_argument("--method", choices=["SARSA", "RSARSA-inspired", "DDQN", "PPO", "All"])
    ap.add_argument("--tick", type=float)
    ap.add_argument("--story", action="store_true", help="start directly in Story Mode (no comparison UI)")
    ap.add_argument("--results", default=str(ROOT / "data" / "results_v12.json"))
    ap.add_argument("--record", default=str(ROOT / "data" / "story_record.json"), help="verified story record")
    ap.add_argument("--collection", choices=["PartA-full", "PartB-full", "PartB-demo"])
    ap.add_argument("--evidence", action="store_true", help="with --screenshot: open the evidence panel")
    ap.add_argument("--evidence-tab", default="Escape rate")
    ap.add_argument("--metrics", action="store_true", help="with --screenshot: open the metrics panel")
    ap.add_argument("--story-delay", type=float, default=2.0, help="seconds of black before the story starts")
    ap.add_argument("--screenshot", metavar="OUT.png", help="render one frame offscreen and exit")
    ap.add_argument("--story-at", type=float, help="with --screenshot: story time in seconds")
    a = ap.parse_args(argv)
    a.offscreen = bool(a.screenshot)
    a.story_only = a.story or a.story_at is not None
    if a.story_at is not None:
        a.story_delay = 0.0

    from evacviewer.app import build_app
    app = build_app(a)

    if a.screenshot:
        if a.story_at is not None:
            app.start_story()
            app.story.render_at(a.story_at)
        else:
            if a.metrics and app.ui:
                app.ui.toggle_metrics()
            app.render_state(force=True)
            if a.evidence:
                app.toggle_evidence()
                app.evidence.show_tab(a.evidence_tab)
        app.graphicsEngine.renderFrame()
        app.graphicsEngine.renderFrame()
        app.win.saveScreenshot(a.screenshot)
        print("saved", a.screenshot)
        return
    if a.story:
        app.start_story()
    app.run()


if __name__ == "__main__":
    main()
