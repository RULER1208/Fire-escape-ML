"""Load replays.json and answer 'what is true at tick t' questions. Pure Python, no Panda3D.

Everything the viewer draws is derived from these functions, so scrubbing to any tick gives
exactly the same picture as playing up to it (no incremental state).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

GRID = 20
SUPPORTED_MAJOR = "1"

# hazard codes, in the same priority order as the notebook's HTML player
NONE, LIGHT, HEAVY, BLOCKED, FIRE = 0, 1, 2, 3, 4


class ReplayFormatError(ValueError):
    pass


@dataclass
class Run:
    method: str
    frames: list
    policy_mode: str
    terminal: dict

    @property
    def last_tick(self) -> int:
        return self.frames[-1]["tick"]

    @property
    def outcome(self) -> str:
        return self.frames[-1]["outcome"]

    def index_at(self, tick: int) -> int:
        """Frame shown at integer tick (held at the terminal frame afterwards)."""
        return max(0, min(int(tick), len(self.frames) - 1))   # ticks are validated consecutive from 0

    def frame_at(self, tick: int) -> dict:
        return self.frames[self.index_at(tick)]

    def cell_at(self, tick: int):
        f = self.frame_at(tick)
        return f["x"], f["y"]

    def pos_at(self, t: float):
        """Continuous (row, col) for smooth motion between recorded frames; waits stay put."""
        t = max(0.0, min(float(t), float(self.last_tick)))
        i = int(math.floor(t))
        a = self.frames[i]
        if i >= len(self.frames) - 1:
            return float(a["x"]), float(a["y"])
        b = self.frames[i + 1]
        u = t - i
        return a["x"] + (b["x"] - a["x"]) * u, a["y"] + (b["y"] - a["y"]) * u

    def trail(self, t: float):
        """Route travelled up to time t: recorded cells 0..floor(t) plus the partial segment."""
        t = max(0.0, min(float(t), float(self.last_tick)))
        i = int(math.floor(t))
        pts = [(float(f["x"]), float(f["y"])) for f in self.frames[: i + 1]]
        if t > i and i + 1 < len(self.frames):
            pts.append(self.pos_at(t))
        return pts

    def waits_until(self, tick: int):
        """Cells where the agent did not move (invalid move / bump), up to tick, with counts."""
        out = {}
        for a, b in zip(self.frames, self.frames[1: self.index_at(tick) + 1]):
            if a["x"] == b["x"] and a["y"] == b["y"]:
                out[(b["x"], b["y"])] = out.get((b["x"], b["y"]), 0) + 1
        return out

    def metrics_until(self, tick: int) -> dict:
        """Running metrics up to the frame shown at `tick` (same definitions as the environment)."""
        f = self.frames[: self.index_at(tick) + 1]
        seen = {(f[0]["x"], f[0]["y"])}
        invalid = revisits = smoke = 0
        for a, b in zip(f, f[1:]):
            p = (b["x"], b["y"])
            if p == (a["x"], a["y"]):
                invalid += 1
            else:
                revisits += p in seen
                seen.add(p)
            smoke += b["exposure"] > a["exposure"]
        last = f[-1]
        return dict(tick=last["tick"], steps=len(f) - 1, reward=last["reward"], exposure=last["exposure"],
                    invalid_moves=invalid, revisits=revisits, smoke_ticks=smoke, cell=(last["x"], last["y"]))

    def moved(self, idx: int) -> bool:
        if idx <= 0:
            return True
        a, b = self.frames[idx - 1], self.frames[idx]
        return (a["x"], a["y"]) != (b["x"], b["y"])


@dataclass
class Scenario:
    raw: dict
    runs: dict = field(default_factory=dict)

    def __post_init__(self):
        r = self.raw
        self.id = r["id"]
        self.collection = r.get("collection", "PartB-full")
        self.scenario_index = r.get("scenario_index")
        self.case = r["case"]
        self.label = r["label"]
        self.map_id = r["map_id"]
        self.map_name = r["map_name"]
        self.issue_label = r["issue_label"]
        self.start = tuple(r["start"])
        self.walls = frozenset(r["walls"])
        self.exits = [divmod(e, GRID) for e in r["exits"]]
        self.exit_ids = frozenset(r["exits"])
        self.fire_tick = r["fire_tick"]
        self.light_tick = r["light_smoke_tick"]
        self.heavy_tick = r["heavy_smoke_tick"]
        self.block_cell = r["blockage"]["cell"]
        self.block_tick = r["blockage"]["tick"]
        self.fire_sources = [divmod(p, GRID) for p in (r.get("fire_sources") or [])]
        for m, run in r["runs"].items():
            self.runs[m] = Run(m, run["frames"], run.get("policy_mode", ""), run["terminal"])

    # ---- hazards (pure functions of the integer tick) ----
    def hazard(self, cell_id: int, tick: int) -> int:
        """Same precedence as the V10 player: wall > fire > exit > blockage > heavy smoke > light smoke."""
        if cell_id in self.walls:
            return NONE
        b = self.fire_tick[cell_id]
        if b >= 0 and tick >= b:
            return FIRE
        if cell_id in self.exit_ids:          # the player always shows an exit as an exit unless it burns
            return NONE
        if cell_id == self.block_cell and self.block_tick >= 0 and tick >= self.block_tick:
            return BLOCKED
        h = self.heavy_tick[cell_id]
        if h >= 0 and tick >= h:
            return HEAVY
        l = self.light_tick[cell_id]
        if l >= 0 and tick >= l:
            return LIGHT
        return NONE

    def hazard_map(self, tick: int):
        """{cell_id: code} for every non-clear cell at this tick."""
        out = {}
        for p in range(GRID * GRID):
            h = self.hazard(p, tick)
            if h:
                out[p] = h
        return out

    def end_tick(self, methods) -> int:
        return max(self.runs[m].last_tick for m in methods if m in self.runs)

    def outcome_summary(self):
        return {m: (r.outcome, r.last_tick) for m, r in self.runs.items()}


@dataclass
class ReplayDB:
    doc: dict
    path: Path

    def __post_init__(self):
        self.methods = [m["id"] for m in self.doc["methods"]]
        self.style = {m["id"]: m for m in self.doc["methods"]}
        self.scenarios = [Scenario(s) for s in self.doc["scenarios"]]
        self.collections = self.doc.get("collections") or {"PartB-full": dict(label="Part B · full evaluation", phase="Part B")}
        self.collection_ids = [c for c in ("PartA-full", "PartB-full", "PartB-demo") if c in self.collections] or list(self.collections)
        self.by_id = {s.id: s for s in self.scenarios}
        self.provenance = self.doc.get("provenance", {})

    def in_collection(self, cid):
        return [s for s in self.scenarios if s.collection == cid]

    def find(self, key: str) -> Scenario:
        """Accept a full id ('PartB/1::multiple_exits'), a case ('1::multiple_exits') or a label."""
        for s in self.scenarios:
            if key in (s.id, s.case, s.label):
                return s
        raise KeyError(f"scenario {key!r} not in replays ({[s.case for s in self.scenarios]})")


def hex_to_rgba(h: str, a: float = 1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def load_replays(path) -> ReplayDB:
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ReplayFormatError(f"{path} not found - run export_replays.py first")
    if doc.get("schema") != "evac-replays":
        raise ReplayFormatError(f"{path}: not an evac-replays document")
    if str(doc.get("schema_version", "")).split(".")[0] != SUPPORTED_MAJOR:
        raise ReplayFormatError(f"{path}: schema_version {doc.get('schema_version')} unsupported (need {SUPPORTED_MAJOR}.x)")
    for s in doc["scenarios"]:
        for m, run in s["runs"].items():
            fr = run["frames"]
            if [f["tick"] for f in fr] != list(range(len(fr))):
                raise ReplayFormatError(f"{s['id']} {m}: frame ticks must be 0,1,2,...")
    return ReplayDB(doc, path)
