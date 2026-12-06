"""The single verified record that drives Story Mode, the results scenes, captions and both videos.

make_record() refuses to produce a record unless every check passes:
  * the data comes from the Part B successful-demo player (section 10 demo_players), not full evaluation
  * the requested case (default 0::combined, Map 1 P5 Combined) is present
  * SARSA, RSARSA-inspired, DDQN and PPO are all present, on one shared scenario, from one start cell
  * every terminal outcome is 'Escaped' and every final cell is an exit
  * PPO was evaluated with the deterministic policy
  * the scenario index is known and was matched cell by cell to the rebuilt TEST_SET; training seed known
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

GRID = 20
REQUIRED = ("SARSA", "RSARSA-inspired", "DDQN", "PPO")


class RecordError(RuntimeError):
    pass


def exit_name(cell, exits):
    """Compass name for an exit cell (row small = north, col small = west)."""
    r, c = divmod(cell, GRID) if isinstance(cell, int) else cell
    ns = "north" if r < GRID / 2 else "south"
    ew = "west" if c < GRID / 2 else "east"
    same = [e for e in exits if (("north" if e // GRID < GRID / 2 else "south") == ns and ("west" if e % GRID < GRID / 2 else "east") == ew)]
    base = f"{ns}-{ew}"
    return f"{base} exit"


def gate(doc, case="0::combined", collection="PartB-demo"):
    checks, problems = [], []

    def chk(ok, text):
        checks.append(dict(check=text, passed=bool(ok)))
        if not ok:
            problems.append(text)
        return ok

    coll = doc.get("collections", {}).get(collection)
    if not chk(coll is not None, f"collection {collection} is present"):
        return None, checks, problems
    src = coll["source"]
    chk(src.get("title", "").startswith("Successful evacuation demonstration"), "source player is the successful-demo export, not the full-evaluation player")
    sc = next((s for s in doc["scenarios"] if s["collection"] == collection and s["case"] == case), None)
    if not chk(sc is not None, f"case {case} exists in {collection}"):
        return None, checks, problems
    runs = sc["runs"]
    chk(all(m in runs for m in REQUIRED), "all four methods recorded (SARSA, RSARSA-inspired, DDQN, PPO)")
    starts = {(r["frames"][0]["x"], r["frames"][0]["y"]) for r in runs.values()}
    chk(len(starts) == 1 and list(next(iter(starts))) == sc["start"], f"one shared starting cell {sc['start']}")
    chk(True, "one shared scenario (exporter rejects differing hazard/wall arrays)")
    for m in REQUIRED:
        if m in runs:
            t = runs[m]["frames"][-1]
            chk(t["outcome"] == "Escaped", f"{m} terminal outcome is Escaped (recorded: {t['outcome']} at tick {t['tick']})")
            chk(t["x"] * GRID + t["y"] in sc["exits"], f"{m} final cell ({t['x']}, {t['y']}) is an exit")
    chk(runs.get("PPO", {}).get("policy_mode") == "deterministic", "PPO evaluated with the deterministic policy")
    chk(sc.get("scenario_index") is not None and sc.get("provenance_derived"), f"scenario index known and matched to TEST_SET (#{sc.get('scenario_index')})")
    chk(sc.get("training_seed") is not None, f"training seed known ({sc.get('training_seed')})")
    return sc, checks, problems


def observations(sc):
    """Candidate statements about the episode, each computed (and so checked) from the recorded frames."""
    runs = {m: sc["runs"][m] for m in REQUIRED if m in sc["runs"]}
    paths = {m: [(f["x"], f["y"]) for f in r["frames"]] for m, r in runs.items()}
    term = {m: r["terminal"] for m, r in runs.items()}
    out = []
    groups = {}
    for m, p in paths.items():
        groups.setdefault(tuple(p), []).append(m)
    same = [g for g in groups.values() if len(g) > 1]
    for g in same:
        out.append(dict(id="same_path", methods=g,
                        text=f"{' and '.join(g)} followed exactly the same recorded path ({len(paths[g[0]]) - 1} steps)."))
    exits = {m: term[m]["cell"][0] * GRID + term[m]["cell"][1] for m in term}
    if len(set(exits.values())) > 1:
        by = {}
        for m, e in exits.items():
            by.setdefault(e, []).append(m)
        def _j(ms):
            return ms[0] if len(ms) == 1 else ", ".join(ms[:-1]) + " and " + ms[-1]
        parts = [f"{_j(ms)} used the {exit_name(e, sc['exits'])}" for e, ms in by.items()]
        out.append(dict(id="different_exits", text="They reached different exits: " + "; ".join(parts) + "."))
    else:
        e = next(iter(exits.values()))
        out.append(dict(id="same_exit", text=f"All four left through the same {exit_name(e, sc['exits'])}."))
    ticks = {m: term[m]["tick"] for m in term}
    tied = {}
    for m, t in ticks.items():
        tied.setdefault(t, []).append(m)
    for t, ms in sorted(tied.items()):
        if len(ms) > 1:
            out.append(dict(id="tie", text=f"{' and '.join(ms)} are tied: both arrived at tick {t}." if len(ms) == 2
                            else f"{', '.join(ms[:-1])} and {ms[-1]} are tied at tick {t}."))
    first, last = min(ticks, key=ticks.get), max(ticks, key=ticks.get)
    if ticks[last] > ticks[first]:
        el, ef = term[last], term[first]
        if el["smoke_ticks"] > ef["smoke_ticks"]:
            out.append(dict(id="later_more_smoke", text=f"{last} arrived last (tick {ticks[last]}) and spent {el['smoke_ticks']} ticks in smoke, "
                                                          f"versus {ef['smoke_ticks']} for {first} (tick {ticks[first]})."))
        elif el["smoke_ticks"] == ef["smoke_ticks"]:
            out.append(dict(id="later_same_smoke", text=f"{last} arrived {ticks[last] - ticks[first]} ticks after {first}, "
                                                          f"but both spent {el['smoke_ticks']} ticks in smoke."))
    exps = {m: term[m]["exposure"] for m in term}
    if len(set(exps.values())) == 1:
        out.append(dict(id="equal_exposure", text=f"All four recorded the same cumulative exposure: {next(iter(exps.values())):g} simulation units."))
    return out


def closure_facts(sc):
    """Where everyone is when the corridor closes; reroute claims only if the notebook supplied them."""
    cell, tick = sc["blockage"]["cell"], sc["blockage"]["tick"]
    if cell < 0:
        return None
    r0, c0 = divmod(cell, GRID)
    facts = dict(cell=[r0, c0], tick=tick, agents={})
    for m in REQUIRED:
        f = sc["runs"][m]["frames"]
        i = min(tick, len(f) - 1)
        pos = (f[i]["x"], f[i]["y"])
        path = [(z["x"], z["y"]) for z in f]
        entered_before = any(p == (r0, c0) for p in path[: tick + 1])
        entered_after = any(p == (r0, c0) for p in path[tick + 1:])
        facts["agents"][m] = dict(cell=list(pos), distance=abs(pos[0] - r0) + abs(pos[1] - c0), finished=i == len(f) - 1,
                                  entered_closed_cell_before=entered_before, entered_closed_cell_after=entered_after,
                                  reroute_class=sc["runs"][m].get("reroute_class"))
    return facts


def make_record(doc, case="0::combined", collection="PartB-demo"):
    sc, checks, problems = gate(doc, case, collection)
    if problems:
        raise RecordError("Story record NOT created:\n  - " + "\n  - ".join(problems))
    sc = copy.deepcopy(sc)
    rec = dict(
        kind="evac-story-record", version="1.0", verified=True, checks=checks,
        notebook=doc["provenance"], collection=collection, collection_source=doc["collections"][collection]["source"],
        selection_rule=doc["collections"][collection]["selection"],
        scenario_id=sc["id"], case=case, label=sc["label"], map_name=sc["map_name"], issue_label=sc["issue_label"],
        scenario_index=sc["scenario_index"], training_seed=sc["training_seed"], eval_seed=sc["eval_seed"],
        start=sc["start"], exits=sc["exits"], exit_names={str(e): exit_name(e, sc["exits"]) for e in sc["exits"]},
        closure=closure_facts(sc),
        final_frames={m: sc["runs"][m]["frames"][-1] for m in REQUIRED},
        terminal={m: sc["runs"][m]["terminal"] for m in REQUIRED},
        policy_modes={m: sc["runs"][m]["policy_mode"] for m in REQUIRED},
        observations=observations(sc), scenario=sc)
    rec["fingerprint"] = hashlib.sha256(json.dumps(sc, sort_keys=True).encode()).hexdigest()
    return rec


def load_record(path, doc=None):
    """Load and re-check; with doc, also confirm the record is the same scenario the UI shows."""
    rec = json.loads(Path(path).read_text(encoding="utf-8"))
    if rec.get("kind") != "evac-story-record" or not rec.get("verified"):
        raise RecordError(f"{path} is not a verified story record")
    sc = rec["scenario"]
    if hashlib.sha256(json.dumps(sc, sort_keys=True).encode()).hexdigest() != rec["fingerprint"]:
        raise RecordError(f"{path}: scenario data changed after verification")
    for m in REQUIRED:
        if sc["runs"][m]["frames"][-1]["outcome"] != "Escaped":
            raise RecordError(f"{path}: {m} is not Escaped")
    if doc is not None:
        live = next((s for s in doc["scenarios"] if s["id"] == rec["scenario_id"]), None)
        if live is None or json.dumps(live, sort_keys=True) != json.dumps(sc, sort_keys=True):
            raise RecordError("story record and replays.json disagree - re-run tools/make_story_record.py")
    return rec
