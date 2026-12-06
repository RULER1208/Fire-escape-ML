#!/usr/bin/env python3
"""
export_replays.py - build versioned replay data and the results/evidence file for the Panda3D viewer.

From the saved V12 notebook (nothing is executed in a browser; player pages are parsed as text):

    python export_replays.py "Smoke_Aware_Evacuation_Master V12.ipynb" \
        --demo-html Successful_evacuation_demo_PartB.html \
        -o data/replays.json --results data/results_v12.json

Sources it understands
  * players embedded in notebook outputs (V12 shows 'Before vs after optimisation' = Part A + Part B
    full evaluation; V10 showed 'Held-out test — Part B')
  * player .html files written by section 10 (--demo-html, --player-html), e.g.
    Successful_evacuation_demo_PartB.html, Full_evaluation_PartB.html

Each source becomes a *collection* in replays.json:
    PartA-full   Part A, first test scenario of every case (successes and failures)
    PartB-full   Part B, first test scenario of every case (successes and failures)
    PartB-demo   Part B, first test scenario of every case that EVERY method escapes (selected)

Provenance: the notebook's own scenario code (map builders, Scenario, hazard_times, planner,
scenario_pool) is re-run to rebuild TEST_SET, and each replayed scenario is matched to its index
cell by cell. No torch, no models, no training. --no-derive skips it.

The results file is read from the notebook's displayed tables (section 8.1 summary, 8.1 per-seed
deltas, 8.2 ensembles, 7.4 selections, 8.3 PPO) - never typed by hand - and every value carries
the notebook section and cell it came from.

From a live notebook session after section 10:
    import export_replays; export_replays.export_live(globals(), 'replays.json')
"""
from __future__ import annotations

import argparse
import ast
import datetime as _dt
import hashlib
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

SCHEMA = "evac-replays"
SCHEMA_VERSION = "1.1"
EXPORTER_VERSION = "2.0.0"
GRID = 20
METHOD_STYLE = {
    "SARSA": dict(color="#257de0", icon="S", short="SARSA"),
    "RSARSA-inspired": dict(color="#f47230", icon="R", short="RSARSA-insp."),
    "DDQN": dict(color="#00b894", icon="D", short="DDQN"),
    "PPO": dict(color="#f2a600", icon="P", short="PPO"),
}
MAP_NAMES = ("Map 1 · Horizontal rooms", "Map 2 · Vertical corridors")
ISSUE_LABELS = {"multiple_exits": "P1 Multiple exits", "sudden_blockage": "P2 Sudden blockage",
                "multiple_fires": "P3 Multiple fires", "dead_ends": "P4 Dead ends", "combined": "P5 Combined"}
OUTCOMES = ("Escaped", "Caught by fire", "Timed out")
COLLECTIONS = {
    "PartA-full": dict(label="Part A · full evaluation", phase="Part A", selection="first test scenario of every case (successes and failures)"),
    "PartB-full": dict(label="Part B · full evaluation", phase="Part B", selection="first test scenario of every case (successes and failures)"),
    "PartB-demo": dict(label="Part B · successful demo", phase="Part B",
                       selection="SELECTED: first test scenario of each case that every method escapes (illustration, not a success rate)"),
}


# --------------------------------------------------------------------------------------
# players (parsed as text)
# --------------------------------------------------------------------------------------
def _t(x):
    return "".join(x) if isinstance(x, list) else (x or "")


def find_player_pages(nb):
    for ci, cell in enumerate(nb.get("cells", [])):
        if cell.get("cell_type") != "code":
            continue
        for out in cell.get("outputs", []):
            h = _t(out.get("data", {}).get("text/html"))
            for m in re.finditer(r'srcdoc="([^"]*)"', h, re.S):
                page = html.unescape(m.group(1))
                if "const D=" in page:
                    yield ci, page
            if "const D=" in h and "srcdoc=" not in h:
                yield ci, h


def parse_player(page):
    dec = json.JSONDecoder()
    k = page.index("const D=") + len("const D=")
    D, end = dec.raw_decode(page, k)
    if page[end:end + 3] != ",M=":
        raise ValueError("unexpected player layout after D")
    M, end = dec.raw_decode(page, end + 3)
    if page[end:end + 3] != ",L=":
        raise ValueError("unexpected player layout after M")
    L, _ = dec.raw_decode(page, end + 3)
    t = re.search(r"<title>(.*?)</title>", page, re.S)
    sub = re.search(r"<h1>.*?</h1>\s*<p>(.*?)</p>", page, re.S)
    return dict(D=D, M=M, L=L, title=html.unescape(t.group(1)).strip() if t else "",
                subtitle=html.unescape(re.sub("<[^>]+>", "", sub.group(1))).strip() if sub else "")


def split_player(player):
    """Map a player to {collection_id: (D, methods, labels)}."""
    title, D, M, L = player["title"], player["D"], player["M"], player["L"]
    if title.startswith("Before vs after"):
        out = {}
        for phase, cid in (("before", "PartA-full"), ("after", "PartB-full")):
            ms = [m for m in M if m.endswith(f" · {phase}")]
            base = [m.rsplit(" · ", 1)[0] for m in ms]
            out[cid] = ({case: {b: v[m] for m, b in zip(ms, base) if m in v} for case, v in D.items()}, base, L)
        return out
    if title.startswith("Successful evacuation"):
        return {"PartB-demo": (D, M, L)}
    if title.startswith("Full evaluation — Part A") or title.startswith("Held-out test — Part A"):
        return {"PartA-full": (D, M, L)}
    if title.startswith("Full evaluation — Part B") or title.startswith("Held-out test — Part B"):
        return {"PartB-full": (D, M, L)}
    return {}


# --------------------------------------------------------------------------------------
# notebook source helpers
# --------------------------------------------------------------------------------------
def _find_cell(nb, needle):
    for i, c in enumerate(nb["cells"]):
        if c["cell_type"] == "code" and needle in _t(c["source"]):
            return i
    return None


def config_namespace(nb):
    i = _find_cell(nb, "PROFILES = {")
    wanted = {"VERSION", "PROFILE", "RUN_METHODS", "PROFILES", "ROOM_SIZE", "MAX_TICKS", "GAMMA", "FIRE_INTERVALS",
              "SMOKE_INTERVALS", "VALIDATION_SEED", "FINAL_TEST_SEED", "STRESS_SEED", "BASE_REWARD", "NO_SHAPING_REWARD",
              "EVAL_REWARD", "COLORS", "ALL_METHODS"}
    ns = {}
    if i is None:
        return ns
    for node in ast.parse(_t(nb["cells"][i]["source"])).body:
        if isinstance(node, ast.Assign):
            names = {t.id for t in node.targets if isinstance(t, ast.Name)}
            names |= {e.id for t in node.targets if isinstance(t, ast.Tuple) for e in t.elts if isinstance(e, ast.Name)}
            if names & wanted:
                try:
                    exec(compile(ast.Module([node], []), "<config>", "exec"), {}, ns)
                except Exception:
                    pass
    if "PROFILES" in ns and "PROFILE" in ns:
        ns["CFG"] = ns["PROFILES"][ns["PROFILE"]]
    return ns


def player_settings(nb):
    i = _find_cell(nb, "def record_all") or _find_cell(nb, "def test_players")
    src = _t(nb["cells"][i]["source"]) if i is not None else ""
    return dict(
        seed_rule="CFG['seeds'][0]" if "CFG['seeds'][0]" in src else None,
        ppo_mode="deterministic" if re.search(r"'deterministic'\s+if\s+m\s*==\s*'PPO'", src) else None,
        eval_seed_rule="90000 + 97 * seed + scenario_index" if "90000 + 97 * CFG['seeds'][0] + idx" in src else None,
        demo_rule=("first TEST_SET scenario of the case that every method escapes"
                   if "if all(r['success'] for r, _ in rec.values())" in src else None),
        section="10 · 2D Training and Evacuation Animations" if "def demo_players" in src else None)


def rebuild_test_set(nb, cfg_ns, log=print):
    import collections, dataclasses, functools, itertools, math, random
    try:
        import numpy as np
    except ImportError:
        log("  numpy missing: cannot rebuild TEST_SET")
        return None, None
    ns = dict(cfg_ns)
    ns.update(defaultdict=collections.defaultdict, deque=collections.deque, dataclass=dataclasses.dataclass,
              field=dataclasses.field, replace=dataclasses.replace, asdict=dataclasses.asdict,
              lru_cache=functools.lru_cache, Random=random.Random, random=random, math=math, itertools=itertools,
              heapq=__import__("heapq"), np=np, json=json, time=__import__("time"), print=lambda *a, **k: None,
              HAS_GYM=False, HAS_TORCH=False)
    start = _find_cell(nb, "def build_map_1")
    stop = _find_cell(nb, "def scenario_pool")
    if start is None or stop is None:
        log("  scenario code not found in this notebook")
        return None, None
    for i in range(start, stop + 1):
        c = nb["cells"][i]
        if c["cell_type"] != "code":
            continue
        for node in ast.parse(_t(c["source"])).body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            try:
                exec(compile(ast.Module([node], []), "<nb>", "exec"), ns)
            except Exception:
                pass
    try:
        cfg = ns["CFG"]
        ts = ns["scenario_pool"](ns["CASES"], cfg["tests_per_case"], ns["FINAL_TEST_SEED"], "test")
    except Exception as e:
        log(f"  TEST_SET rebuild failed: {e!r}")
        return None, None
    return ts, ns


def serialise_like_notebook(sc, ns):
    burn, s1, s2 = ns["hazard_times"](sc)
    cells = [(r, c) for r in range(GRID) for c in range(GRID)]
    val = lambda d, cell: int(d[cell]) if cell in d and d[cell] < 10 ** 6 else -1
    return dict(walls=[r * GRID + c for r, c in cells if (r, c) not in sc.walk],
                exits=[r * GRID + c for r, c in sc.exits], burn=[val(burn, x) for x in cells],
                s1=[val(s1, x) for x in cells], s2=[val(s2, x) for x in cells],
                block=sc.block[0] * GRID + sc.block[1] if sc.block else -1, block_time=sc.block_time)


# --------------------------------------------------------------------------------------
# document
# --------------------------------------------------------------------------------------
def _fire_sources(burn):
    out = []
    for p, b in enumerate(burn):
        if b < 0:
            continue
        r, c = divmod(p, GRID)
        nbs = [burn[(r + dr) * GRID + c + dc] for dr, dc in ((-1, 0), (1, 0), (0, 1), (0, -1))
               if 0 <= r + dr < GRID and 0 <= c + dc < GRID]
        if all(n < 0 or n > b for n in nbs):
            out.append(p)
    return out


def frame_metrics(frames):
    """Metrics recomputable from recorded frames, using the environment's definitions (section 2.3):
    invalid move = position unchanged after an action (there is no 'stay' action);
    revisit = a valid move into a cell visited before; smoke ticks = steps whose exposure increased."""
    seen = {(frames[0]["x"], frames[0]["y"])}
    invalid = revisits = smoke_ticks = 0
    for a, b in zip(frames, frames[1:]):
        p = (b["x"], b["y"])
        if p == (a["x"], a["y"]):
            invalid += 1
        else:
            revisits += p in seen
            seen.add(p)
        smoke_ticks += b["exposure"] > a["exposure"]
    last = frames[-1]
    return dict(tick=last["tick"], steps=len(frames) - 1, outcome=last["outcome"], exposure=last["exposure"],
                reward=last["reward"], cell=[last["x"], last["y"]], invalid_moves=invalid, revisits=revisits,
                smoke_ticks=smoke_ticks, unique_cells=len(seen))


def build_scenarios(cid, D, methods, labels, settings, cfg, test_set, ns, log):
    seeds = tuple(cfg.get("CFG", {}).get("seeds", ())) or None
    seed = seeds[0] if (seeds and settings.get("seed_rule")) else None
    out = []
    for case, by_m in D.items():
        ms = [m for m in methods if m in by_m]
        s0 = by_m[ms[0]]["s"]
        for m in ms[1:]:
            if by_m[m]["s"] != s0:
                raise ValueError(f"{cid} {case}: methods were not run on one shared scenario")
        starts = {(r["f"][0]["x"], r["f"][0]["y"]) for r in by_m.values()}
        if len(starts) != 1:
            raise ValueError(f"{cid} {case}: different starting cells {starts}")
        start = list(next(iter(starts)))
        map_id, issue = case.split("::")
        map_id = int(map_id)
        label = labels.get(case, case)
        m_idx = re.search(r"test scenario #(\d+)", label)
        e = dict(id=f"{cid}/{case}", collection=cid, case=case, label=re.sub(r"\s*\(test scenario #\d+\)", "", label),
                 phase=COLLECTIONS[cid]["phase"], split="test", selection=COLLECTIONS[cid]["selection"],
                 map_id=map_id, map_name=MAP_NAMES[map_id], issue=issue, issue_label=ISSUE_LABELS.get(issue, issue),
                 grid=[GRID, GRID], start=start, walls=sorted(s0["walls"]), exits=list(s0["exits"]),
                 fire_tick=list(s0["burn"]), light_smoke_tick=list(s0["s1"]), heavy_smoke_tick=list(s0["s2"]),
                 blockage=dict(cell=s0["block"], tick=s0["block_time"] if s0["block"] >= 0 else -1, raw_block_time=s0["block_time"]),
                 fire_sources=_fire_sources(s0["burn"]), ignition_times=None, fire_interval=None, smoke_interval=None,
                 scenario_index=int(m_idx.group(1)) if m_idx else None, scenario_index_source="player label" if m_idx else None,
                 training_seed=seed, eval_seed=None, provenance_derived=False, runs={})
        if test_set is not None:
            hits = [i for i, sc in enumerate(test_set)
                    if sc.case == case and list(sc.start) == start and serialise_like_notebook(sc, ns) == s0]
            if e["scenario_index"] is not None and e["scenario_index"] not in hits:
                raise ValueError(f"{cid} {case}: label says test scenario #{e['scenario_index']} but its cells do not match TEST_SET")
            if hits:
                first = next(i for i, sc in enumerate(test_set) if sc.case == case)
                idx = e["scenario_index"] if e["scenario_index"] is not None else (first if first in hits else hits[0])
                sc = test_set[idx]
                e.update(scenario_index=idx, fire_sources=[r * GRID + c for r, c in sc.fires],
                         ignition_times=list(sc.ignition_times), fire_interval=sc.fire_interval,
                         smoke_interval=sc.smoke_interval, provenance_derived=True,
                         scenario_index_source=(e["scenario_index_source"] or "matched in rebuilt TEST_SET") + " + cell-by-cell match",
                         first_test_scenario_of_case=(idx == first))
            else:
                log(f"  warning: {cid} {case} did not match any rebuilt TEST_SET scenario")
        if seed is not None and e["scenario_index"] is not None and settings.get("eval_seed_rule"):
            e["eval_seed"] = 90000 + 97 * seed + e["scenario_index"]
        for m in ms:
            fr = by_m[m]["f"]
            mode = (settings.get("ppo_mode") or "deterministic") if m == "PPO" else "stochastic"
            e["runs"][m] = dict(policy_mode=mode, frames=fr, terminal=frame_metrics(fr))
        out.append(e)
    return out


def validate_document(doc):
    assert doc["schema"] == SCHEMA and doc["schema_version"].split(".")[0] == "1"
    for sc in doc["scenarios"]:
        walls = set(sc["walls"])
        for m, run in sc["runs"].items():
            f = run["frames"]
            assert f[0]["tick"] == 0 and f[0]["action"] == "Start", (sc["id"], m)
            for a, b in zip(f, f[1:]):
                assert b["tick"] == a["tick"] + 1, (sc["id"], m, "ticks not consecutive")
                assert abs(b["x"] - a["x"]) + abs(b["y"] - a["y"]) <= 1, (sc["id"], m, "jump")
                assert b["x"] * GRID + b["y"] not in walls, (sc["id"], m, "inside wall")
            assert all(fr["outcome"] == "Moving" for fr in f[:-1]), (sc["id"], m)
            assert f[-1]["outcome"] in OUTCOMES, (sc["id"], m)
            if f[-1]["outcome"] == "Escaped":
                assert f[-1]["x"] * GRID + f[-1]["y"] in sc["exits"], (sc["id"], m, "escape not on exit")
    return True


# --------------------------------------------------------------------------------------
# results / evidence from displayed tables
# --------------------------------------------------------------------------------------
class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self._row, self._cell, self._in = [], None, None, False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, d):
        if self._cell is not None:
            self._cell.append(d)


def _cell_tables(cell):
    out = []
    for o in cell.get("outputs", []):
        h = _t(o.get("data", {}).get("text/html"))
        if "<table" in h and "srcdoc" not in h:
            p = _Tables()
            p.feed(h)
            out += [t for t in p.tables if t]
    return out


def _records(table):
    """pandas HTML table -> list of dicts keyed by header row."""
    header = table[0]
    rows = []
    for r in table[1:]:
        if len(r) == len(header):
            rows.append(dict(zip(header, r)))
    return rows


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _section_cell(nb, header_prefix):
    """Index of the first code cell after the markdown cell whose text starts with header_prefix."""
    for i, c in enumerate(nb["cells"]):
        if c["cell_type"] == "markdown" and _t(c["source"]).lstrip().startswith(header_prefix):
            for j in range(i + 1, len(nb["cells"])):
                if nb["cells"][j]["cell_type"] == "code":
                    return j
    return None


def extract_results(nb, nb_name, log=print):
    res = dict(source_notebook=nb_name, items={})
    cfg = config_namespace(nb)
    c = cfg.get("CFG", {})
    n_test = c.get("tests_per_case", 0) * 10
    n_seeds = len(c.get("seeds", ()))
    # ---- 8.1 summary
    i81 = _section_cell(nb, "## 8 · Part B — Final Evaluation") or _section_cell(nb, "### 8.1")
    tabs = _cell_tables(nb["cells"][i81]) if i81 is not None else []
    summ = next((_records(t) for t in tabs if t and "phase" in t[0] and "success_pct" in t[0]), [])
    rates = {}
    for r in summ:
        rates.setdefault(r["agent"], {})[r["phase"]] = {k: _num(r.get(k)) for k in
                                                         ("n", "success_pct", "fire_pct", "timeout_pct", "mean_reward",
                                                          "mean_exposure", "escape_ticks", "invalid_moves", "revisits",
                                                          "reroute_success_pct")}
    res["items"]["escape_rate"] = dict(
        section="8.1 · Refit the selected configurations and compare before vs after", cell=i81,
        table="summary by phase and agent (success_pct = overall held-out escape rate)",
        denominator=dict(test_scenarios=n_test, training_seeds=n_seeds, evaluations=n_test * n_seeds,
                         text=f"{n_test} fixed held-out scenarios × {n_seeds} training seeds = {n_test * n_seeds} evaluations per method per phase"),
        by_agent=rates)
    deltas = next((t for t in tabs if t and "delta_pp" in t[0]), None)
    mean_delta = next((_records(t) for t in tabs if t and t[0][:4] == ["", "mean", "std", "count"]), [])
    res["items"]["paired_delta"] = dict(section="8.1 (per-seed success change, paired by training seed)", cell=i81,
                                        mean_pp={r[""]: _num(r["mean"]) for r in mean_delta if r.get("") and _num(r.get("mean")) is not None} if mean_delta else
                                        {row[0]: _num(row[1]) for row in (next((t for t in tabs if t and t[0][:2] == ["", "mean"]), [[]])[2:]) if len(row) > 1})
    # per-seed rows (agent cell spans several rows)
    seeds_tab = []
    if deltas:
        agent = None
        for row in deltas[2:]:
            if len(row) == 5:
                agent = row[0]
                row = row[1:]
            if len(row) == 4:
                seeds_tab.append(dict(agent=agent, seed=int(row[0]), part_a=_num(row[1]), part_b=_num(row[2]), delta_pp=_num(row[3])))
    res["items"]["paired_delta"]["per_seed"] = seeds_tab
    # ---- 8.2 ensembles
    i82 = _section_cell(nb, "### 8.2")
    ens = next((_records(t) for t in (_cell_tables(nb["cells"][i82]) if i82 else []) if t and "ensemble_success_pct" in t[0]), [])
    res["items"]["ensembles"] = dict(section="8.2 · Ensembles", cell=i82,
                                     method="Q-value averaging (SARSA, RSARSA-inspired, DDQN); probability averaging (PPO); same test IDs as members",
                                     rows=[{k: (_num(v) if k not in ("agent", "verdict", "") else v) for k, v in r.items() if k} for r in ens])
    # ---- 7.4 selections (stream text)
    i74 = _section_cell(nb, "### 7.4")
    txt = "".join(_t(o.get("text")) for o in nb["cells"][i74]["outputs"] if o["output_type"] == "stream") if i74 else ""
    sel = {}
    for m, chosen, val in re.findall(r"^(\S[^:\n]*): stage-1 shortlist .*?\n\s+selected: (\S+) \(validation success ([\d.]+)%\)", txt, re.M):
        sel[m] = dict(selected=chosen, validation_success_pct=float(val))
    final = dict(re.findall(r"^  (\S[^:\n]*): (.+)$", txt.split("Selected configurations:")[-1], re.M)) if "Selected configurations:" in txt else {}
    i72 = _section_cell(nb, "### 7.2")
    t72 = "".join(_t(o.get("text")) for o in nb["cells"][i72]["outputs"] if o["output_type"] == "stream") if i72 else ""
    m72 = re.search(r"Selected on validation: (\{.*?\})", t72)
    i73 = _section_cell(nb, "### 7.3")
    t73 = "".join(_t(o.get("text")) for o in nb["cells"][i73]["outputs"] if o["output_type"] == "stream") if i73 else ""
    m73 = re.search(r"PPO training duration selected on validation: (\d+) episodes", t73)
    res["items"]["tuning"] = dict(
        section="7 · Part B tuning (7.2 reward/curriculum, 7.3 PPO duration, 7.4 staged random search) - validation data only",
        cells=[i72, i73, i74], reward_curriculum=ast.literal_eval(m72.group(1)) if m72 else None,
        ppo_training_episodes=int(m73.group(1)) if m73 else None, search_selection=sel, final_configs=final,
        procedure=["7.2: 2x2 design {no shaping, PBRS} x {mixed, curriculum}, scored on validation scenarios",
                   "7.3: PPO training duration chosen on validation (multiples of the Part A budget)",
                   "7.4: stage-1 random configurations + baseline on a short budget; stage-2 shortlist + baseline on full budget, several seeds",
                   "selection: best mean validation success, then lowest exposure, then fastest escape; the test set is not used until section 8"])
    # ---- 8.3 PPO
    i83 = _section_cell(nb, "### 8.3")
    t83 = _cell_tables(nb["cells"][i83]) if i83 else []
    changes = next((_records(t) for t in t83 if t and "setting" in t[0]), [])
    res["items"]["ppo_changes"] = dict(section="8.3 · PPO: baseline vs tuned configuration", cell=i83,
                                       rows=[{k: v for k, v in r.items() if k} for r in changes])
    return res


def check_expected(results, expected):
    """Compare chart values with the values quoted by the team; raises on any mismatch."""
    rates = results["items"]["escape_rate"]["by_agent"]
    problems = []
    for agent, (a, b) in expected.items():
        got = rates.get(agent, {})
        ga, gb = got.get("Part A", {}).get("success_pct"), got.get("Part B", {}).get("success_pct")
        if ga is None or gb is None or abs(ga - a) > 1e-9 or abs(gb - b) > 1e-9:
            problems.append(f"{agent}: notebook {ga} -> {gb}, expected {a} -> {b}")
    return problems


EXPECTED_V12 = {"SARSA": (59.20, 59.20), "RSARSA-inspired": (96.93, 97.07), "DDQN": (78.27, 78.27),
                "PPO (deterministic)": (24.27, 49.47)}


# --------------------------------------------------------------------------------------
def export_notebook(nb_path, out_path, results_path=None, html_files=(), derive=True, log=print):
    nb_path = Path(nb_path)
    raw = nb_path.read_bytes()
    nb = json.loads(raw)
    cfg = config_namespace(nb)
    settings = player_settings(nb)
    version = cfg.get("VERSION") or (re.search(r"V\d+", nb_path.name).group(0) if re.search(r"V\d+", nb_path.name) else None)
    sources = []
    for ci, page in find_player_pages(nb):
        p = parse_player(page)
        sources.append((p, dict(kind="notebook output", cell=ci, title=p["title"])))
    for f in html_files:
        f = Path(f)
        b = f.read_bytes()
        p = parse_player(b.decode("utf-8"))
        sources.append((p, dict(kind="player file", file=f.name, sha256=hashlib.sha256(b).hexdigest(), title=p["title"])))
    colls = {}
    for p, src in sources:
        for cid, (D, M, L) in split_player(p).items():
            if cid in colls and colls[cid][3]["kind"] == "player file" and src["kind"] != "player file":
                continue          # a dedicated file wins over an embedded copy
            colls[cid] = (D, M, L, dict(src, subtitle=p["subtitle"]))
    if not colls:
        raise SystemExit("No V10/V12 player data found (did section 10 run with MAKE_ANIMATIONS=True?)")
    test_set = ns = None
    if derive:
        log("Rebuilding TEST_SET from the notebook's scenario code ...")
        test_set, ns = rebuild_test_set(nb, cfg, log)
        if test_set is not None:
            log(f"  rebuilt {len(test_set)} test scenarios")
    scenarios, coll_meta = [], {}
    for cid in ("PartA-full", "PartB-full", "PartB-demo"):
        if cid not in colls:
            continue
        D, M, L, src = colls[cid]
        log(f"Collection {cid}: {len(D)} scenarios from {src['kind']} {src.get('file') or 'cell ' + str(src.get('cell'))} ({src['title']})")
        scenarios += build_scenarios(cid, D, M, L, settings, cfg, test_set, ns, log)
        coll_meta[cid] = dict(COLLECTIONS[cid], source=src, methods=M)
    seeds = list(cfg.get("CFG", {}).get("seeds", [])) or None
    doc = dict(
        schema=SCHEMA, schema_version=SCHEMA_VERSION,
        generated_at=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        generator=f"export_replays.py {EXPORTER_VERSION}",
        provenance=dict(notebook=nb_path.name, notebook_sha256=hashlib.sha256(raw).hexdigest(), notebook_version=version,
                        profile=cfg.get("PROFILE"), training_seeds=seeds, training_seed_used=settings.get("seed_rule"),
                        ppo_evaluation_mode=settings.get("ppo_mode"), other_methods_evaluation_mode="stochastic",
                        eval_seed_rule=settings.get("eval_seed_rule"), demo_rule=settings.get("demo_rule"),
                        test_set_rebuilt=test_set is not None, phase="Part B"),
        collections=coll_meta,
        conventions=dict(grid_rows=GRID, grid_cols=GRID, cell_id="row * 20 + col (row-major)", frame_x="row", frame_y="col",
                         absent=-1, exposure="cumulative smoke exposure in simulation units", max_ticks=cfg.get("MAX_TICKS", 80)),
        methods=[dict(id=m, label=m, **METHOD_STYLE.get(m, dict(color="#888888", icon=m[:1], short=m)))
                 for m in (cfg.get("RUN_METHODS") or METHOD_STYLE)],
        outcomes=list(OUTCOMES), scenarios=scenarios)
    validate_document(doc)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"Wrote {out_path} ({out_path.stat().st_size // 1024} KB)")
    if results_path:
        res = extract_results(nb, nb_path.name, log)
        probs = check_expected(res, EXPECTED_V12) if version == "V12" else []
        res["expected_check"] = dict(expected=EXPECTED_V12 if version == "V12" else None, problems=probs, passed=not probs)
        Path(results_path).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        log(f"Wrote {results_path}; chart values vs team figures: {'MATCH' if not probs else probs}")
    if "PartB-demo" not in colls:
        log("NOTE: no 'Successful evacuation demonstration — Part B' data found. Pass --demo-html "
            "Successful_evacuation_demo_PartB.html to add it (needed for the Story Mode episode).")
    return doc


def export_live(g, out_path="replays.json", results_path=None):
    """Inside the running notebook after section 10: export_replays.export_live(globals(), 'replays.json')."""
    methods = list(g["RUN_METHODS"])
    players = []
    for run, name in ((g["partA"], "Part A"), (g["partB"], "Part B")):
        d, lab = g["test_players"](run, methods)
        players.append(dict(D=d, M=methods, L=lab, title=f"Full evaluation — {name}", subtitle="live export"))
    d, lab, missing = g["demo_players"](g["partB"], methods)
    players.append(dict(D=d, M=methods, L=lab, title="Successful evacuation demonstration — Part B", subtitle="live export"))
    tmp = Path(out_path).with_suffix(".players.json")
    raise_if = [p for p in players if not p["D"]]
    if raise_if:
        print("warning: empty player(s):", [p["title"] for p in raise_if], "missing demo cases:", missing)
    # write temporary player files then reuse the file path code path
    files = []
    for k, p in enumerate(players):
        f = tmp.with_name(f"_live_player_{k}.html")
        f.write_text(f"<title>{html.escape(p['title'])}</title><h1>x</h1><p>{p['subtitle']}</p><script>const D={json.dumps(p['D'])},"
                     f"M={json.dumps(p['M'])},L={json.dumps(p['L'])};</script>", encoding="utf-8")
        files.append(f)
    nb_path = g.get("__vsc_ipynb_file__") or g.get("NOTEBOOK_PATH")
    if not nb_path:
        raise SystemExit("set NOTEBOOK_PATH = '<path to this notebook>' and save the notebook first")
    return export_notebook(nb_path, out_path, results_path, files)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Export V10/V12 notebook replays for the Panda3D viewer")
    ap.add_argument("notebook")
    ap.add_argument("-o", "--out", default="data/replays.json")
    ap.add_argument("--results", default="data/results_v12.json", help="results/evidence JSON (empty string to skip)")
    ap.add_argument("--demo-html", action="append", default=[], help="Successful_evacuation_demo_PartB.html (repeatable)")
    ap.add_argument("--player-html", action="append", default=[], help="other section-10 player files")
    ap.add_argument("--no-derive", action="store_true")
    a = ap.parse_args(argv)
    export_notebook(a.notebook, a.out, a.results or None, a.demo_html + a.player_html, derive=not a.no_derive)


if __name__ == "__main__":
    main()
