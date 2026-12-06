"""Caption script -> timeline. One timeline drives Story Mode, the subtitles and both videos.

Line duration = recorded narration length (if a WAV for that line id exists) or a reading-speed estimate,
plus a short pause and any 'hold'. Beat duration = max(beat minimum, its lines). The replay beats spread
their ticks over whatever time the narration needs, so narration sets the overall duration.
"""
from __future__ import annotations

import json
import re
import wave
from pathlib import Path

NUM = {1: "one", 2: "two", 3: "three", 4: "four"}
PAD = 0.45            # silence after each line
LEAD = 0.5            # silence at the start of a beat with lines


def rc(cell):
    return f"row {cell[0]}, column {cell[1]}"


def _join(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def facts(rec, results):
    sc = rec["scenario"]
    cl = rec["closure"]
    f = dict(start_r=rec["start"][0], start_c=rec["start"][1], n_exits=NUM.get(len(rec["exits"]), len(rec["exits"])),
             scenario_index=rec["scenario_index"], training_seed=rec["training_seed"],
             n_escaped=NUM.get(sum(t["outcome"] == "Escaped" for t in rec["terminal"].values()), "?"))
    f["everyone"] = "all four" if f["n_escaped"] == "four" else f"all {f['n_escaped']}"
    if cl:
        f.update(closure_tick=cl["tick"], closure_r=cl["cell"][0], closure_c=cl["cell"][1])
        groups = {}
        for m, a in cl["agents"].items():
            groups.setdefault(tuple(a["cell"]), []).append(m)
        parts = []
        if len(groups) == 1:
            cell, ms = next(iter(groups.items()))
            d = cl["agents"][ms[0]]["distance"]
            parts.append(f"All {NUM.get(len(ms), len(ms))} agents are at {rc(cell)}" + (", next to the closed cell" if d == 1 else ""))
            groups = {}
        for cell, ms in groups.items():
            d = cl["agents"][ms[0]]["distance"]
            near = " (next to the closed cell)" if d == 1 else ""
            verb = "is" if len(ms) == 1 else "are"
            parts.append(f"{_join(ms)} {verb} at {rc(cell)}{near}")
        f["closure_positions"] = "; ".join(parts) + "."
        before = [m for m, a in cl["agents"].items() if a["entered_closed_cell_before"]]
        rer = {m: a["reroute_class"] for m, a in cl["agents"].items() if a.get("reroute_class")}
        if rer:      # only when the notebook's own classification was supplied
            f["closure_entry"] = "Notebook rerouting classes: " + "; ".join(f"{m}: {c}" for m, c in rer.items()) + "."
        elif before:
            f["closure_entry"] = f"{_join(before)} had already passed through that cell before it closed."
        else:
            f["closure_entry"] = "None of the four had passed through that cell before it closed."
    obs = rec["observations"]
    f["_observations"] = obs
    it = results["items"]
    rates = it["escape_rate"]["by_agent"]
    pdm = it["paired_delta"]["mean_pp"]
    den = it["escape_rate"]["denominator"]
    mp = re.match(r"Map (\d+)", rec["map_name"])
    f.update(map_label=f"Map {mp.group(1)}" if mp else rec["map_name"], issue_text=re.sub(r"^P\d+\s+", "", rec["issue_label"]),
             short_label=rec["label"].replace(" P5 ", " ").replace("M1 ", "M1 ").strip())
    f.update(denominator=den["text"],
             denominator_spoken=f"{den['test_scenarios']} fixed held-out scenarios times {den['training_seeds']} training seeds, "
                                f"{den['evaluations']} evaluations per method per phase",
             rs_delta=f"{pdm['RSARSA-inspired']:+.2f}",
             rs_change=("rises by" if pdm['RSARSA-inspired'] > 0 else "falls by" if pdm['RSARSA-inspired'] < 0 else "is unchanged at") + f" {abs(pdm['RSARSA-inspired']):.2f}", ppo_a=f"{rates['PPO (deterministic)']['Part A']['success_pct']:.2f}",
             ppo_b=f"{rates['PPO (deterministic)']['Part B']['success_pct']:.2f}", ppo_gain=f"{pdm['PPO (deterministic)']:.2f}")
    ens = {r["agent"]: r for r in it["ensembles"]["rows"]}
    p = ens.get("PPO (deterministic)")
    if p:
        f.update(ppo_ens=f"{p['ensemble_success_pct']:.1f}", ppo_best=f"{p['member_best_pct']:.1f}")
    return f


def _wav_len(p):
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / w.getframerate()


def build_timeline(script_path, rec, results, voice_dir=None):
    script = json.loads(Path(script_path).read_text(encoding="utf-8"))
    fx = facts(rec, results)
    sel = script.get("observation", "auto")
    obs = fx.pop("_observations")
    chosen = next((o for o in obs if o["id"] == sel), obs[0] if obs else dict(text=""))
    fx["observation"] = chosen["text"]
    fx["observation_id"] = chosen.get("id")
    wps = script.get("words_per_second", 2.5)
    voice = {}
    if voice_dir:
        for p in Path(voice_dir).glob("*.wav"):
            voice[p.stem] = p
    beats, lines, t = [], [], 0.0
    for b in script["beats"]:
        start = t
        cur = start + (LEAD if b["lines"] else 0.0)
        blines = []
        for ln in b["lines"]:
            try:
                text = ln["text"].format(**fx)
            except KeyError as e:
                raise SystemExit(f"script line {ln['id']}: unknown placeholder {e}")
            text = re.sub(r"\s+", " ", text).strip()
            words = len(text.split())
            if ln["id"] in voice:
                speak = _wav_len(voice[ln["id"]])
                src = "recorded"
            else:
                speak = max(1.6, 0.6 + words / wps)
                src = "estimate"
            item = dict(id=ln["id"], beat=b["id"], text=text, start=round(cur, 3), end=round(cur + speak, 3),
                        hold=ln.get("hold", 0.0), card=ln.get("card", False), heading=ln.get("heading"),
                        timing=src, voice=str(voice[ln["id"]]) if ln["id"] in voice else None)
            blines.append(item)
            cur = cur + speak + PAD + ln.get("hold", 0.0)
        dur = max(b["min"], cur - start)
        beats.append(dict(id=b["id"], start=round(start, 3), end=round(start + dur, 3)))
        lines += blines
        t = start + dur
    return dict(script=str(script_path), status=script.get("status"), facts={k: v for k, v in fx.items()},
                beats=beats, lines=lines, duration=round(t, 3),
                timing_source="recorded narration" if voice else "reading-speed estimate (no narration yet)")


def beat(tl, name):
    b = next(x for x in tl["beats"] if x["id"] == name)
    return b["start"], b["end"]


def srt_time(s):
    ms = int(round(s * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def write_srt(tl, path):
    out = []
    for i, ln in enumerate(tl["lines"], 1):
        end = ln["end"] + min(0.4, PAD)
        out.append(f"{i}\n{srt_time(ln['start'])} --> {srt_time(end)}\n{ln['text']}\n")
    Path(path).write_text("\n".join(out), encoding="utf-8")
    return path
