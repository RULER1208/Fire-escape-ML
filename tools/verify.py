#!/usr/bin/env python3
"""
Verification for the V12 viewer, the story record and the videos.

    python tools/verify.py --notebook "Smoke_Aware_Evacuation_Master V12.ipynb" [--demo-html Successful_evacuation_demo_PartB.html]
                           [--videos videos/]

1. Replay data   - every collection in replays.json equals the player data it came from (re-extracted from the
                   notebook / demo file), frame for frame.
2. Chart values  - results_v12.json re-extracted from the notebook tables and compared; the team's quoted figures checked;
                   notebook section + cell recorded for each value.
3. Story record  - gate re-run (same scenario and start, all four Escaped, PPO deterministic, index + seed); routes and
                   final ticks printed; record identical to the scenario the UI shows.
4. UI demo       - drives the real UI offscreen: switch algorithms, replay the closure, scrub backwards, reproduce the final
                   results; compares what is drawn with an independent copy of the notebook player's logic; saves screenshots.
5. Story timing  - Story Mode stepped frame by frame: every caption appears, the replay matches the frames, the epilogue
                   starts after the measured results, final frame black.
6. Videos        - (if --videos) both MP4s: 1920x1080, 30 fps, same duration, identical video stream, audio present,
                   no-voice edition has music/effects, narrated edition louder where the narrator speaks.
"""
import argparse
import copy
import hashlib
import json
import math
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FAIL = []
PENDING = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print("  FAIL:", msg)
    return cond


def js_color(s, p, vt):
    if p in s["walls"]:
        return "wall"
    if s["burn"][p] >= 0 and vt >= s["burn"][p]:
        return "fire"
    if p in s["exits"]:
        return "exit"
    if p == s["block"] and vt >= s["block_time"]:
        return "block"
    if s["s2"][p] >= 0 and vt >= s["s2"][p]:
        return "heavy"
    if s["s1"][p] >= 0 and vt >= s["s1"][p]:
        return "light"
    return "floor"


def expected(raw_case, methods, t):
    end = max(raw_case[m]["f"][-1]["tick"] for m in methods)
    vt = min(t, end)
    s = raw_case[methods[0]]["s"]
    col = {p: js_color(s, p, vt) for p in range(400)}
    e = dict(fire=sorted(p for p, c in col.items() if c == "fire"), heavy=sorted(p for p, c in col.items() if c == "heavy"),
             light=sorted(p for p, c in col.items() if c == "light"), blocked=any(c == "block" for c in col.values()), trails={}, agents={})
    for m in methods:
        f = raw_case[m]["f"]
        i = max(k for k in range(len(f)) if f[k]["tick"] <= min(vt, f[-1]["tick"]))
        e["trails"][m] = [(float(z["x"]), float(z["y"])) for z in f[: i + 1]]
        e["agents"][m] = (f[i]["x"], f[i]["y"])
    return e


def compare(scene, exp, tag):
    d = scene.debug
    for k in ("fire", "heavy", "light", "blocked"):
        check(d[k] == exp[k], f"{tag}: {k} differs")
    for m, pts in exp["trails"].items():
        check(d["trails"][m] == pts, f"{tag}: trail {m} differs")
        a = d["agents"][m]
        check((a["row"], a["col"]) == exp["agents"][m], f"{tag}: agent {m} at {(a['row'], a['col'])} expected {exp['agents'][m]}")


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True).stdout
    return json.loads(out)


def video_md5(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-c", "copy", "-f", "md5", "-"],
                          capture_output=True, text=True).stdout.strip()


def mean_volume(path, start=None, dur=None):
    cmd = ["ffmpeg", "-hide_banner"] + (["-ss", str(start), "-t", str(dur)] if start is not None else []) + \
          ["-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"]
    err = subprocess.run(cmd, capture_output=True, text=True).stderr
    for line in err.splitlines():
        if "mean_volume" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0])
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--notebook", required=True)
    ap.add_argument("--demo-html", action="append", default=[])
    ap.add_argument("--data", default=str(ROOT / "data" / "replays.json"))
    ap.add_argument("--results", default=str(ROOT / "data" / "results_v12.json"))
    ap.add_argument("--record", default=str(ROOT / "data" / "story_record.json"))
    ap.add_argument("--videos", help="folder with the two MP4s + timing json")
    ap.add_argument("--shots", default=str(ROOT / "verification" / "ui_demo"))
    ap.add_argument("--scrubs", type=int, default=25)
    ap.add_argument("--case", default="0::combined")
    a = ap.parse_args()

    import export_replays as ex
    from evacviewer.data import load_replays
    from evacviewer.record import RecordError, gate, load_record

    nb = json.loads(Path(a.notebook).read_text(encoding="utf-8"))
    doc = json.loads(Path(a.data).read_text(encoding="utf-8"))
    db = load_replays(a.data)

    # ---------------------------------------------------------------- 1
    print("1. Replay data vs source players")
    raw = {}
    srcs = [ex.parse_player(p) for _, p in ex.find_player_pages(nb)] + [ex.parse_player(Path(f).read_text(encoding="utf-8")) for f in a.demo_html]
    for p in srcs:
        for cid, (D, M, L) in ex.split_player(p).items():
            raw[cid] = D
    n = 0
    for sc in doc["scenarios"]:
        src = raw.get(sc["collection"], {}).get(sc["case"])
        if not check(src is not None, f"{sc['id']}: no source player data to compare with"):
            continue
        for m, run in sc["runs"].items():
            check(run["frames"] == src[m]["f"], f"{sc['id']} {m}: frames differ")
            s = src[m]["s"]
            check(sc["fire_tick"] == s["burn"] and sc["light_smoke_tick"] == s["s1"] and sc["heavy_smoke_tick"] == s["s2"]
                  and sc["blockage"]["cell"] == s["block"], f"{sc['id']}: hazards differ")
            n += len(run["frames"])
    print(f"   collections {list(doc['collections'])}: {len(doc['scenarios'])} scenarios, {n} frames identical to source")
    full_b = db.find("PartB-full/0::combined")
    print(f"   full-evaluation M1 P5 Combined (test #{full_b.scenario_index}): " +
          ", ".join(f"{m} {r.outcome} t{r.last_tick}" for m, r in full_b.runs.items()))

    # ---------------------------------------------------------------- 2
    print("2. Chart and evidence values vs notebook tables")
    res = json.loads(Path(a.results).read_text(encoding="utf-8"))
    fresh = ex.extract_results(nb, Path(a.notebook).name)
    check(fresh["items"] == res["items"], "results_v12.json differs from a fresh extraction")
    probs = ex.check_expected(fresh, ex.EXPECTED_V12)
    check(not probs, f"team figures differ from notebook: {probs}")
    er = fresh["items"]["escape_rate"]
    from evacviewer.charts import chart_rows
    for agent, mid, b, af, d in chart_rows(fresh):
        print(f"   {agent:20s} {b:6.2f}% -> {af:6.2f}%  change {d:+.2f} pp   [section 8.1, cell {er['cell']}; change: 8.1 per-seed mean]")
    print(f"   denominator: {er['denominator']['text']}  [config PROFILES['STANDARD'] tests_per_case x 10 cases; seeds]")
    ens = {r["agent"]: r for r in fresh["items"]["ensembles"]["rows"]}
    print(f"   ensemble (8.2, cell {fresh['items']['ensembles']['cell']}): PPO det. {ens['PPO (deterministic)']['ensemble_success_pct']}% vs best member "
          f"{ens['PPO (deterministic)']['member_best_pct']}% ({ens['PPO (deterministic)']['verdict']})")

    # ---------------------------------------------------------------- 3
    print("3. Story record")
    rec = None
    _, checks, problems = gate(doc, a.case)
    for c in checks:
        print(("   PASS " if c["passed"] else "   FAIL ") + c["check"])
    if problems:
        print("   -> Story record cannot be created yet (see FAIL lines). Videos must not be produced.")
        FAIL.append("story record gate: " + "; ".join(problems))
    else:
        try:
            rec = load_record(a.record, doc)
            for m, t in rec["terminal"].items():
                f = rec["scenario"]["runs"][m]["frames"]
                print(f"   {m:16s} {t['outcome']} t{t['tick']} exit {rec['exit_names'][str(t['cell'][0] * 20 + t['cell'][1])]} exposure {t['exposure']:g}")
                print("                    " + " ".join(f"({z['x']},{z['y']})" for z in f))
        except (RecordError, FileNotFoundError) as e:
            check(False, f"story record: {e}")

    # ---------------------------------------------------------------- 4
    print("4. UI demonstration (offscreen, real scene)")
    from types import SimpleNamespace
    from evacviewer.app import build_app
    args = SimpleNamespace(data=a.data, size=(1920, 1080), fullscreen=False, msaa=4, scenario=None, method=None, tick=None, story=False,
                           story_delay=0.0, offscreen=True, story_only=False, results=a.results, record=a.record, collection=None)
    app = build_app(args)
    shots = Path(a.shots)
    shots.mkdir(parents=True, exist_ok=True)

    def shot(name):
        app.graphicsEngine.renderFrame(); app.graphicsEngine.renderFrame()
        app.win.saveScreenshot(str(shots / f"{name}.png"))

    demo_id = rec["scenario_id"] if rec else "PartB-full/0::combined"
    sc = db.by_id[demo_id]
    app.select_collection(sc.collection)
    app.select_scenario(demo_id)
    rawc = raw[sc.collection][sc.case]
    # switch algorithms
    for sel in db.methods + ["All"]:
        app.select_methods(sel)
        ms = db.methods if sel == "All" else [sel]
        check(app.end_tick() == max(sc.runs[m].last_tick for m in ms), f"end tick for {sel}")
        app.scrub_to(app.end_tick())
        compare(app.scene, expected(rawc, ms, app.end_tick()), f"switch {sel}")
    print(f"   switched SARSA / RSARSA-inspired / DDQN / PPO / All on {demo_id}")
    app.select_methods("All")
    if sc.block_cell >= 0:
        bt = sc.block_tick
        app.scrub_to(bt - 1)
        check(not app.scene.debug["blocked"], "corridor open before the closure tick")
        app.scrub_to(bt)
        check(app.scene.debug["blocked"] and not app.scene._closure_nodes[0].isHidden(), "closure drawn and highlighted at its tick")
        shot("01_all_at_closure")
        print(f"   closure replayed: open at tick {bt - 1}, closed + highlighted at tick {bt}")
    app.select_methods("SARSA")
    app.scrub_to(app.end_tick())
    shot("02_single_SARSA_final")
    app.select_methods("All")
    end = app.end_tick()
    app.scrub_to(end)
    final_state = copy.deepcopy(app.scene.debug)
    for t in (end, end // 2, 1, 0):
        app.scrub_to(t)
        compare(app.scene, expected(rawc, db.methods, t), f"scrub back to t={t}")
    shot("03_scrubbed_back_tick0")
    app.scrub_to(end)
    check(app.scene.debug["trails"] == final_state["trails"] and app.scene.debug["agents"] == final_state["agents"], "scrub back + forward differs")
    for m in db.methods:
        r = sc.runs[m]
        check(r.outcome == rawc[m]["f"][-1]["outcome"] and r.last_tick == rawc[m]["f"][-1]["tick"], f"final result {m}")
        if rec:
            check(r.outcome == rec["terminal"][m]["outcome"] and r.last_tick == rec["terminal"][m]["tick"]
                  and r.frames[-1]["exposure"] == rec["terminal"][m]["exposure"], f"UI final result {m} differs from the video record")
    app.ui.toggle_metrics()
    app.render_state(force=True)
    shot("04_final_with_metrics")
    app.ui.toggle_metrics()
    app.toggle_evidence()
    shot("05_evidence_escape_rate")
    app.evidence.show_tab("Failures"); shot("06_evidence_failures")
    app.evidence.show_tab("Ensembles"); shot("07_evidence_ensembles")
    app.evidence.show_tab("Limitations"); shot("08_evidence_limitations")
    app.evidence.hide()
    rng = random.Random(7)
    k = 0
    for s in db.scenarios:
        app.select_collection(s.collection)
        app.select_scenario(s.id)
        rc = raw[s.collection][s.case]
        for sel in ["All"] + db.methods:
            app.select_methods(sel)
            ms = db.methods if sel == "All" else [sel]
            for t in [0, app.end_tick()] + [rng.randint(0, app.end_tick()) for _ in range(a.scrubs)]:
                app.scrub_to(t)
                compare(app.scene, expected(rc, ms, t), f"{s.id}/{sel}/t={t}")
                k += 1
    print(f"   {k} scrub states across all collections match the notebook player logic; screenshots in {shots}")

    # ---------------------------------------------------------------- 5
    if rec:
        print("5. Story Mode timeline")
        from evacviewer.script import build_timeline
        from evacviewer.story import SCRIPT
        tlp = Path(a.videos) / "M1_Combined_PartB_timing.json" if a.videos else None
        tl = json.loads(tlp.read_text(encoding="utf-8")) if tlp and tlp.exists() else build_timeline(SCRIPT, rec, res)
        app.story_timing = tl
        app.start_story()
        d = app.story
        seen_caps = set()
        for i in range(int(d.duration * 30) + 1):
            st = i / 30
            d.render_at(st)
            if d.caption.getColorScale()[3] > 0.9:
                seen_caps.add(d.caption.getText() if hasattr(d.caption, "getText") else d.caption["text"])
            if d.B["replay_a"][0] <= st < d.B["scene_a"][1]:
                rt = d.tick_at(st)
                if rt == int(rt):
                    e = expected(rawc, db.methods, int(rt))
                    for m in db.methods:
                        check(app.scene.debug["trails"][m] == e["trails"][m], f"story t={st:.2f} trail {m}")
        cap_lines = [ln["text"] for ln in tl["lines"] if not ln["card"]]
        missing = [t for t in cap_lines if t not in seen_caps]
        check(not missing, f"captions never fully visible: {missing}")
        check(d.B["scene_b"][1] <= d.B["marker"][0] < d.B["epilogue"][0], "epilogue must follow the measured results")
        check(d.fade.getColorScale()[3] > 0.99, "final frame not black")
        print(f"   {len(cap_lines)} captions all shown; duration {d.duration:.1f}s ({tl['timing_source']})")

    # ---------------------------------------------------------------- 6
    if a.videos:
        print("6. Videos")
        vd = Path(a.videos)
        nov, nar = vd / "M1_Combined_PartB_NoVoice_1080p.mp4", vd / "M1_Combined_PartB_Narrated_1080p.mp4"
        tl = json.loads((vd / "M1_Combined_PartB_timing.json").read_text(encoding="utf-8"))
        PENDING.clear()
        for f in (nov, nar):
            if f is nar and not f.exists():
                PENDING.append("Narrated edition not built yet: it needs the team's recorded narration (narration/L01.wav ...)")
                print("   PENDING:", PENDING[-1])
                continue
            if not check(f.exists(), f"{f.name} missing"):
                continue
            p = ffprobe(f)
            v = next(s for s in p["streams"] if s["codec_type"] == "video")
            check(v["width"] == 1920 and v["height"] == 1080 and v["r_frame_rate"] == "30/1", f"{f.name}: not 1920x1080 30 fps")
            check(any(s["codec_type"] == "audio" for s in p["streams"]), f"{f.name}: no audio")
            check(abs(float(p["format"]["duration"]) - tl["duration"]) < 0.2, f"{f.name}: duration differs from timeline")
            print(f"   {f.name}: {v['width']}x{v['height']} {v['r_frame_rate']} {float(p['format']['duration']):.2f}s mean {mean_volume(f):.1f} dB")
        if nov.exists() and nar.exists():
            check(video_md5(nov) == video_md5(nar), "video streams differ between editions")
            check((mean_volume(nov) or -99) > -40, "no-voice edition has no music/effects")
            ln = max((x for x in tl["lines"] if x.get("voice")), key=lambda x: x["end"] - x["start"], default=None)
            if ln:
                dv, dn = mean_volume(nar, ln["start"], ln["end"] - ln["start"]), mean_volume(nov, ln["start"], ln["end"] - ln["start"])
                check(dv is not None and dn is not None and dv > dn, "narrated edition not louder during narration")
                print(f"   during {ln['id']}: narrated {dv:.1f} dB vs no-voice {dn:.1f} dB; video streams identical")
    print()
    if FAIL:
        print(f"VERIFICATION: {len(FAIL)} problem(s)")
        for f in FAIL[:12]:
            print("  -", f)
        sys.exit(1)
    print("ALL CHECKS PASSED" + (f"  ({len(PENDING)} item pending: {PENDING[0]})" if PENDING else ""))


if __name__ == "__main__":
    main()
