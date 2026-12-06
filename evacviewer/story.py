"""Story Mode v2 (V12): one verified record + results + an approved caption script -> a repeatable film.

Order: fictional wartime opening -> project question -> shared start, exits and hazard legend ->
the four agents -> 'Selected held-out demonstration' replay on one shared tick clock, paused at the
corridor closure -> Scene A (recorded outcomes of this episode) -> Scene B (overall held-out escape
rate before/after tuning) -> team interpretation cards -> marked fictional epilogue -> end card.

Everything is a pure function of story time, so live playback, the subtitles and the exported
videos share exactly one timeline. The replay uses the recorded frames unchanged.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectGui import DirectFrame
from direct.gui.OnscreenText import OnscreenText
from panda3d.core import NodePath, TextNode, TransparencyAttrib

from .audio import ensure_sounds
from .camera import ISO_EL
from .charts import draw_chart
from .data import hex_to_rgba
from .geometry import MeshBuilder
from .record import REQUIRED
from .scene import C_BLOCK, C_EXIT, C_FIRE, C_HEAVY, C_LIGHT, OUTCOME_COLORS, cell_xy, door_cell
from .script import PAD, beat, build_timeline

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "story" / "script_v12.json"
DESCRIPTIONS = {
    "SARSA": "Tabular, on-policy temporal-difference learning",
    "RSARSA-inspired": "SARSA plus a radar guidance score computed from the full map",
    "DDQN": "Double Deep Q-Network: a neural network estimates action values",
    "PPO": "Proximal Policy Optimisation, deterministic policy at evaluation",
}


def smooth(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def lerp(a, b, u):
    return a + (b - a) * u


def win(st, a, b, fi=0.5, fo=0.5):
    if st < a or st > b:
        return 0.0
    return min(1.0, (st - a) / fi if fi else 1.0, (b - st) / fo if fo else 1.0)


def keyframes(st, keys):
    if st <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= st < t1:
            u = smooth((st - t0) / (t1 - t0)) if t1 > t0 else 1.0
            return tuple(lerp(a, b, u) for a, b in zip(v0, v1))
    return keys[-1][1]


class PuffSystem:
    """Deterministic cosmetic smoke: each puff's state is a closed-form function of time."""

    def __init__(self, parent, n, color, seed, emitters, life, drift, rise, spread, size, alpha):
        self.root = parent.attachNewNode("puffs")
        self.root.setTransparency(TransparencyAttrib.MAlpha)
        self.root.setDepthWrite(False)
        self.root.setBin("transparent", 20)
        self.root.setLightOff(1)
        mb = MeshBuilder("puff")
        mb.blob(0, 0, 0, 1.0, (1, 1, 1, 1))
        proto = NodePath(mb.node())
        rng = random.Random(seed)
        self.p = [dict(np=proto.copyTo(self.root), e=i % len(emitters), phase=rng.random() * life,
                       j=(rng.uniform(-1, 1), rng.uniform(-1, 1)), s=rng.uniform(0.75, 1.25), shade=rng.uniform(0.85, 1.1))
                  for i in range(n)]
        self.color, self.emitters, self.life = color, emitters, life
        self.drift, self.rise, self.spread, self.size, self.alpha = drift, rise, spread, size, alpha

    def update(self, t, intensity):
        if intensity <= 0.001:
            self.root.hide()
            return
        self.root.show()
        for q in self.p:
            age = (t + q["phase"]) % self.life
            u = age / self.life
            ex, ey, ez = self.emitters[q["e"]]
            sp = self.spread * math.sqrt(u)
            q["np"].setPos(ex + self.drift[0] * age + q["j"][0] * sp, ey + self.drift[1] * age + q["j"][1] * sp, ez + self.rise * age)
            s = (self.size[0] + (self.size[1] - self.size[0]) * u) * q["s"]
            q["np"].setScale(s, s, s * 0.8)
            c = self.color
            q["np"].setColorScale(c[0] * q["shade"], c[1] * q["shade"], c[2] * q["shade"], self.alpha * math.sin(math.pi * u) * intensity)


class StoryDirector:
    def __init__(self, app, rec, results, start_delay=0.0, timing=None):
        self.app, self.db, self.scene = app, app.db, app.scene
        self.rec, self.results = rec, results
        self.sc = self.db.by_id[rec["scenario_id"]]
        self.methods = [m for m in REQUIRED if m in self.sc.runs]
        self.tl = timing or build_timeline(SCRIPT, rec, results, voice_dir=ROOT / "narration" if (ROOT / "narration").is_dir() else None)
        self.duration = self.tl["duration"]
        self.B = {b["id"]: (b["start"], b["end"]) for b in self.tl["beats"]}
        self.delay = start_delay
        self.clock, self.paused = 0.0, False
        self._sfx, self._voice, self._playing = {}, {}, {}
        runs = self.sc.runs
        self.escaped = [m for m in self.methods if runs[m].outcome == "Escaped"]
        self.end_tick = max(runs[m].last_tick for m in self.methods)
        self.cl_tick = self.sc.block_tick if self.sc.block_cell >= 0 else None
        self.fire_xy = cell_xy(*self.sc.fire_sources[0]) if self.sc.fire_sources else (10, 10)
        self.start_xy = cell_xy(*self.sc.start)
        self.replay_view = self._frame(right=0.25)
        self.scene_a_view = self._frame(right=0.47)
        self._plan_epilogue()
        self.cues = self._cues()

    # ------------------------------------------------------------------ framing
    def _frame(self, right, top=0.11, bottom=0.14):
        pts = [cell_xy(f["x"], f["y"]) for m in self.methods for f in self.sc.runs[m].frames]
        pts += [cell_xy(*e) for e in self.sc.exits] + [cell_xy(*c) for c in self.sc.fire_sources]
        if self.sc.block_cell >= 0:
            pts.append(cell_xy(*divmod(self.sc.block_cell, 20)))
        el = math.radians(ISO_EL)
        us = [(x + y) / math.sqrt(2) for x, y in pts]
        vs = [(y - x) / math.sqrt(2) * math.sin(el) for x, y in pts]
        uc, vc = (max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2
        free_aspect = (1 - right) * 16 / 9 / (1 - top - bottom)
        need = max(max(vs) - min(vs) + 3.5, (max(us) - min(us) + 3.5) / free_aspect, 10.0)
        x_c = (uc - vc / math.sin(el)) / math.sqrt(2)
        y_c = (uc + vc / math.sin(el)) / math.sqrt(2)
        return (x_c, y_c, 0.0, min(need, 24.0), 45.0, 0.0, right, top, bottom)

    def _plan_epilogue(self):
        """Walk each escaped agent out of its door and round the outside to one assembly spot (story only)."""
        off = 2.3
        def out_point(e):
            (dr, dc), side = door_cell(e)
            x, y = cell_xy(dr, dc)
            v = {"n": (0, 1), "s": (0, -1), "e": (1, 0), "w": (-1, 0)}[side]
            return (x, y), (x + v[0] * (off - 0.5), y + v[1] * (off - 0.5)), side
        lo, hi = -off + 0.5, 20 + off - 0.5     # rectangle around the building at the outside offset

        def perim(p):
            x, y = p
            if abs(y - hi) < 1e-6: return x - lo                          # north edge, west->east
            if abs(x - hi) < 1e-6: return (hi - lo) + (hi - y)            # east edge, north->south
            if abs(y - lo) < 1e-6: return 2 * (hi - lo) + (hi - x)        # south edge, east->west
            return 3 * (hi - lo) + (y - lo)                               # west edge, south->north

        def at(s):
            L = hi - lo
            s %= 4 * L
            if s < L: return (lo + s, hi)
            if s < 2 * L: return (hi, hi - (s - L))
            if s < 3 * L: return (hi - (s - 2 * L), lo)
            return (lo, lo + (s - 3 * L))

        exits_used = {}
        for m in self.escaped:
            c = tuple(self.sc.runs[m].terminal["cell"])
            exits_used.setdefault(c, []).append(m)
        main = max(exits_used, key=lambda k: len(exits_used[k])) if exits_used else self.sc.exits[0]
        _, main_out, side = out_point(main)
        vx, vy = {"n": (0, 1), "s": (0, -1), "e": (1, 0), "w": (-1, 0)}[side]
        self.face_h = {(0, -1): 0, (0, 1): 180, (1, 0): 90, (-1, 0): -90}[(vx, vy)]     # face back towards the building
        spots = [(-1.3, 0.0), (-0.45, 0.45), (0.45, -0.05), (1.3, 0.4)]
        px, py = -vy, vx
        self.walk, self.walk_len = {}, {}
        for i, m in enumerate(self.escaped):
            c = tuple(self.sc.runs[m].terminal["cell"])
            door, outp, _ = out_point(c)
            a, b = spots[i % 4]
            tgt = (main_out[0] + px * a + vx * b, main_out[1] + py * a + vy * b)
            path = [cell_xy(*c), door, outp]
            s0, s1 = perim(outp), perim((main_out[0], main_out[1]))
            L4 = 4 * (hi - lo)
            d = (s1 - s0) % L4
            step = 1.0 if d <= L4 / 2 else -1.0
            dist = d if step > 0 else L4 - d
            k = 1.0
            while k < dist:
                path.append(at(s0 + step * k))
                k += 1.0
            path.append(tgt)
            self.walk[m] = path
            self.walk_len[m] = sum(math.dist(p, q) for p, q in zip(path, path[1:]))
        self.group_xy = (sum(p[-1][0] for p in self.walk.values()) / max(1, len(self.walk)),
                         sum(p[-1][1] for p in self.walk.values()) / max(1, len(self.walk))) if self.walk else main_out

    # ------------------------------------------------------------------ audio cues (shared with export)
    def _cues(self):
        B = self.B
        e0, e1 = B["exterior"]
        f0, f1 = B["fire"]
        s0 = B["setup"][0]
        a0, a1 = B["scene_a"][0], B["team"][1]
        m0 = B["marker"][0]
        p0, p1 = B["epilogue"]
        end = self.duration
        cl0 = B["closure"][0]
        self.flashes = ((e0 + 0.6 * (e1 - e0), 0.75), (e0 + 0.85 * (e1 - e0), 0.35))
        cues = [dict(sound="siren", start=e0 + 0.5, end=e1 + 0.4, gain=0.5, fade_in=0.8, fade_out=1.4),
                dict(sound="boom", start=self.flashes[0][0] + 0.35, end=self.flashes[0][0] + 4.3, gain=0.9),
                dict(sound="boom", start=self.flashes[1][0] + 0.45, end=self.flashes[1][0] + 4.4, gain=0.4),
                dict(sound="crackle", start=f0, end=f1, gain=0.5, loop=True, fade_in=0.3, fade_out=0.6),
                dict(sound="crackle", start=f1, end=m0, gain=0.16, loop=True, fade_in=0.6, fade_out=1.0),
                dict(sound="boom", start=cl0 + 0.1, end=cl0 + 4.0, gain=0.22),
                dict(sound="pad", start=a0, end=a1 + 0.5, gain=0.32, loop=True, fade_in=2.0, fade_out=2.0),
                dict(sound="wind", start=p0, end=end - 3, gain=0.42, loop=True, fade_in=2.0, fade_out=4.0),
                dict(sound="crackle", start=p0, end=p1 - 2, gain=0.26, loop=True, fade_in=1.0, fade_out=3.0),
                dict(sound="drone", start=p1 - 4, end=end, gain=0.34, fade_in=3.0, fade_out=4.0)]
        return cues

    # ------------------------------------------------------------------ setup
    def start(self):
        app = self.app
        self.scene.load(self.sc)
        self.scene.set_quadrant(0)
        self.scene.closure_label_on = False
        app.setBackgroundColor(0, 0, 0, 1)
        self._build_world_labels()
        self._build_overlay()
        self.puff_fire = PuffSystem(self.scene.fx, 46, (0.30, 0.29, 0.29), 11, [(self.fire_xy[0], self.fire_xy[1], 0.6)],
                                    life=6.0, drift=(-0.12, 0.05), rise=0.75, spread=1.2, size=(0.25, 1.1), alpha=0.55)
        doors = [cell_xy(*door_cell(tuple(self.sc.runs[m].terminal["cell"]))[0]) for m in self.escaped] or [self.fire_xy]
        em = [(x, y, 0.6) for x, y in doors] + [(self.fire_xy[0] + dx, self.fire_xy[1] + dy, 1.0) for dx, dy in ((0, 0), (-3, 2), (-6, -1), (3, -3))]
        gx, gy = self.group_xy
        dx, dy = gx - doors[0][0], gy - doors[0][1]
        n = math.hypot(dx, dy) or 1
        self.puff_out = PuffSystem(self.scene.fx, 140, (0.33, 0.31, 0.30), 23, em, life=7.5, drift=(dx / n * 0.36, dy / n * 0.36),
                                   rise=0.2, spread=3.0, size=(0.35, 1.7), alpha=0.3)
        self._load_sounds()
        self.render_at(0.0)

    def _billboard(self, text, x, y, z, card, scale=0.3):
        tn = TextNode("lbl")
        tn.setText(text)
        if self.app.font_bold:
            tn.setFont(self.app.font_bold)
        tn.setAlign(TextNode.ACenter)
        tn.setTextColor(1, 1, 1, 1)
        tn.setCardColor(*card)
        tn.setCardAsMargin(0.3, 0.3, 0.14, 0.12)
        np_ = self.labels.attachNewNode(tn)
        np_.setScale(scale)
        np_.setPos(x, y, z)
        np_.setBillboardPointEye()
        np_.setLightOff(1)
        np_.setBin("fixed", 57)
        np_.setDepthTest(False)
        np_.setDepthWrite(False)
        np_.setTransparency(TransparencyAttrib.MAlpha)
        return np_

    def _build_world_labels(self):
        self.labels = self.scene.root.attachNewNode("story_labels")
        sx, sy = self.start_xy
        self.lbl_start = self._billboard("shared start", sx, sy - 0.2, 1.35, (0.12, 0.14, 0.18, 0.92))
        self.lbl_exits = []
        for e in self.sc.exits:
            x, y = cell_xy(*e)
            name = self.rec["exit_names"][str(e[0] * 20 + e[1])]
            self.lbl_exits.append(self._billboard(name, x, y, 1.75, (0.18, 0.55, 0.3, 0.95), 0.26))
        mb = MeshBuilder("start_ring")
        mb.ring(sx, sy, 0.03, 0.42, 0.55, (1, 1, 1, 1), n=28)
        self.start_ring = self.labels.attachNewNode(mb.node())
        self.start_ring.setTransparency(TransparencyAttrib.MAlpha)
        self.start_ring.setLightOff(1)
        if self.sc.block_cell >= 0:
            bx, by = cell_xy(*divmod(self.sc.block_cell, 20))
            self.lbl_closure = self._billboard(f"closes at tick {self.cl_tick}", bx, by, 1.35, (0.42, 0.28, 0.66, 0.95), 0.26)
        else:
            self.lbl_closure = None

    def _build_overlay(self):
        app = self.app
        a = app.getAspectRatio()
        self.a = a
        self.ov = app.aspect2d.attachNewNode("story_overlay")
        self.ov.setTransparency(TransparencyAttrib.MAlpha)
        f, fb, fs, fsi = app.font, app.font_bold, app.font_serif, app.font_serif_i

        def txt(text, pos, scale, font, fg=(1, 1, 1, 1), align=TextNode.ACenter, parent=None, wrap=None):
            return OnscreenText(parent=parent or self.ov, text=text, pos=pos, scale=scale, font=font, fg=fg, align=align,
                                wordwrap=wrap, mayChange=True, shadow=(0, 0, 0, 0.55), shadowOffset=(0.04, 0.04))

        def panel(x0, x1, y0, y1, col=(0.04, 0.06, 0.1, 0.9), parent=None):
            return DirectFrame(parent=parent or self.ov, frameColor=col, relief=DGG.FLAT, frameSize=(x0, x1, y0, y1))

        self.txt, self.panel = txt, panel
        self.grade = panel(-3, 3, -1, 1, (0.12, 0.16, 0.35, 1))
        self.flash = panel(-3, 3, -1, 1, (1.0, 0.86, 0.62, 1))
        self.dim = panel(-3, 3, -1, 1, (0.02, 0.03, 0.05, 1))
        # --- legend (setup -> scene A), top-right
        lg = panel(a - 0.86, a - 0.04, 0.12, 0.8, (0.04, 0.06, 0.1, 0.88))
        txt("Map legend", (a - 0.82, 0.72), 0.042, fb, align=TextNode.ALeft, parent=lg)
        items = [((1, 1, 1, 1), "Shared start"), (C_EXIT, f"Exit ({len(self.sc.exits)})"), (C_FIRE, "Fire"),
                 (C_HEAVY, "Heavy smoke"), (C_LIGHT, "Light smoke"),
                 (C_BLOCK, f"Corridor closure (tick {self.cl_tick})" if self.cl_tick is not None else "Corridor closure")]
        for i, (col, lab) in enumerate(items):
            y = 0.63 - i * 0.082
            DirectFrame(parent=lg, frameColor=col, relief=DGG.FLAT, frameSize=(a - 0.82, a - 0.77, y - 0.012, y + 0.038))
            txt(lab, (a - 0.74, y), 0.036, f, align=TextNode.ALeft, parent=lg)
        self.legend = lg
        # --- demonstration label band (top-left)
        r = self.rec
        p = r["notebook"]
        self.demo_title = f"Selected held-out demonstration · {self._short()} · Part B"
        prov = (f"after tuning · test scenario #{r['scenario_index']} · training seed {r['training_seed']} · "
                f"PPO deterministic · {p.get('notebook_version') or ''} · selected: every method escapes (illustration, not a success rate)")
        self.band = panel(-a, a, 0.8, 1.0, (0.02, 0.03, 0.06, 0.78))
        self.band_t = txt(self.demo_title, (-a + 0.06, 0.905), 0.056, fb, align=TextNode.ALeft)
        self.band_s = txt(prov, (-a + 0.06, 0.835), 0.034, f, fg=(0.86, 0.9, 0.97, 1), align=TextNode.ALeft)
        self.tick_lbl = txt("", (a - 0.06, 0.875), 0.07, fb, align=TextNode.ARight)
        # big label (label beat)
        self.lbl_band = panel(-a, a, -0.12, 0.28, (0.02, 0.03, 0.06, 0.78))
        self.lbl_big = txt(self.demo_title, (0, 0.11), 0.085, fb)
        self.lbl_sub = txt(prov, (0, -0.0), 0.036, f, fg=(0.88, 0.92, 0.98, 1))
        # --- agent intro cards (right)
        self.cards = {}
        for i, m in enumerate(self.methods):
            st_ = self.db.style[m]
            card = panel(0, 1.24, -0.19, 0, (0.06, 0.08, 0.12, 0.9))
            card.setPos(a - 1.3, 0, 0.62 - i * 0.225)
            DirectFrame(parent=card, frameColor=hex_to_rgba(st_["color"]), relief=DGG.FLAT, frameSize=(0, 0.15, -0.19, 0))
            OnscreenText(parent=card, text=st_["icon"], pos=(0.075, -0.125), scale=0.1, font=fb, fg=(1, 1, 1, 1))
            OnscreenText(parent=card, text=m, pos=(0.19, -0.072), scale=0.056, font=fb, fg=hex_to_rgba(st_["color"]), align=TextNode.ALeft)
            OnscreenText(parent=card, text=DESCRIPTIONS.get(m, ""), pos=(0.19, -0.135), scale=0.034, font=f,
                         fg=(0.9, 0.92, 0.96, 1), align=TextNode.ALeft, wordwrap=30)
            self.cards[m] = card
        # --- replay method cards (right column)
        self.hud = {}
        for i, m in enumerate(self.methods):
            st_ = self.db.style[m]
            fr = panel(0, 0.84, -0.18, 0, (0.05, 0.07, 0.11, 0.88))
            fr.setPos(a - 0.9, 0, 0.7 - i * 0.2)
            DirectFrame(parent=fr, frameColor=hex_to_rgba(st_["color"]), relief=DGG.FLAT, frameSize=(0, 0.02, -0.18, 0))
            OnscreenText(parent=fr, text=f"{st_['icon']}  {m}", pos=(0.045, -0.052), scale=0.044, font=fb,
                         fg=hex_to_rgba(st_["color"]), align=TextNode.ALeft)
            l1 = OnscreenText(parent=fr, text="", pos=(0.045, -0.103), scale=0.034, font=f, fg=(0.92, 0.94, 0.97, 1), align=TextNode.ALeft, mayChange=True)
            l2 = OnscreenText(parent=fr, text="", pos=(0.045, -0.153), scale=0.036, font=fb, fg=(0.8, 0.84, 0.9, 1), align=TextNode.ALeft, mayChange=True)
            self.hud[m] = (fr, l1, l2)
        self.pause_badge = panel(-0.62, 0.62, 0.66, 0.77, (0.42, 0.28, 0.66, 0.95))
        self.pause_txt = txt(f"Paused at tick {self.cl_tick} · the corridor closes", (0, 0.695), 0.046, fb)
        # --- Scene A table (right)
        self.tableA = self._scene_a_table(a, panel, txt, f, fb)
        # --- Scene B chart
        self.chartB = self.ov.attachNewNode("chartB")
        DirectFrame(parent=self.chartB, frameColor=(0.03, 0.05, 0.08, 0.94), relief=DGG.FLAT, frameSize=(-a + 0.15, a - 0.15, -0.66, 0.78))
        OnscreenText(parent=self.chartB, text="What changed after tuning?", pos=(-a + 0.25, 0.66), scale=0.066, font=fb,
                     fg=(1, 1, 1, 1), align=TextNode.ALeft)
        OnscreenText(parent=self.chartB, text="Overall held-out escape rate · Part A (before) vs Part B (after tuning)",
                     pos=(-a + 0.25, 0.585), scale=0.04, font=f, fg=(0.85, 0.88, 0.93, 1), align=TextNode.ALeft)
        self.chart_root, self.chart_nodes = draw_chart(self.chartB, self.results, self.db.style, f, fb, x0=-a + 0.25, y0=0.48,
                                                      width=2 * a - 0.5, row_h=0.215, scale=1.05)
        den = self.results["items"]["escape_rate"]["denominator"]["text"]
        OnscreenText(parent=self.chartB, text=den, pos=(-a + 0.25, -0.5), scale=0.04, font=fb, fg=(0.95, 0.85, 0.55, 1), align=TextNode.ALeft)
        OnscreenText(parent=self.chartB, text=f"PPO shown with its deterministic policy, as in the replay · source: V12 section "
                     f"{self.results['items']['escape_rate']['section'].split(' ')[0]} (cell {self.results['items']['escape_rate']['cell']})",
                     pos=(-a + 0.25, -0.57), scale=0.03, font=f, fg=(0.7, 0.74, 0.8, 1), align=TextNode.ALeft)
        # --- question + team cards (generic card)
        self.card_panel = panel(-1.45, 1.45, -0.42, 0.45, (0.03, 0.05, 0.09, 0.93))
        self.card_head = txt("", (0, 0.3), 0.06, fb, fg=(0.95, 0.85, 0.55, 1))
        self.card_body = txt("", (0, 0.15), 0.058, f, wrap=42)
        # --- captions
        self.cap_band = panel(-a, a, -1.0, -0.78, (0, 0, 0, 0.62))
        self.caption = txt("", (0, -0.86), 0.05, f, wrap=62)
        # --- epilogue marker + tag, fade + black texts
        self.marker_big = txt("Fictional epilogue · The simulation ends at the exit", (0, 0.05), 0.075, fs)
        self.marker_sub = txt("What follows is a story. It is not produced by the model and does not change the results.", (0, -0.08), 0.042, f,
                              fg=(0.85, 0.88, 0.92, 1))
        self.tag_band = panel(-a, -a + 1.62, 0.84, 0.96, (0, 0, 0, 0.55))
        self.tag = txt("Fictional epilogue · The simulation ends at the exit", (-a + 0.06, 0.885), 0.045, fs, align=TextNode.ALeft)
        self.fade = panel(-3, 3, -1, 1, (0, 0, 0, 1))
        self.title = txt("Malaya, 1940s · A fictional story", (0, 0.0), 0.095, fs)
        self.title_rule = DirectFrame(parent=self.ov, frameColor=(0.85, 0.78, 0.62, 1), relief=DGG.FLAT, frameSize=(-0.55, 0.55, -0.004, 0.004), pos=(0, 0, -0.08))
        self.black_txt = txt("", (0, 0.05), 0.07, fsi, wrap=38)
        self.end1 = txt("Fictional epilogue · The simulation ends at the exit", (0, 0.22), 0.066, fs)
        self.end2 = txt("", (0, 0.05), 0.046, f, fg=(0.88, 0.9, 0.94, 1), wrap=56)

    def _short(self):
        lab = self.rec["label"]                       # e.g. 'M1 P5 Combined'
        parts = lab.split()
        return f"{parts[0]} {' '.join(parts[2:])}" if len(parts) > 2 and parts[1].startswith("P") else lab

    def _scene_a_table(self, a, panel, txt, f, fb):
        root = self.ov.attachNewNode("tableA")
        x0 = a - 1.62
        panel(x0, a - 0.05, -0.44, 0.77, (0.03, 0.05, 0.09, 0.93), parent=root)
        OnscreenText(parent=root, text="How did they escape this episode?", pos=(x0 + 0.05, 0.67), scale=0.05, font=fb, fg=(1, 1, 1, 1), align=TextNode.ALeft)
        OnscreenText(parent=root, text="recorded outcomes · exposure in simulation units", pos=(x0 + 0.05, 0.615), scale=0.03, font=f,
                     fg=(0.72, 0.77, 0.84, 1), align=TextNode.ALeft)
        cols = [("method", x0 + 0.05, TextNode.ALeft), ("outcome", x0 + 0.5, TextNode.ALeft), ("arrival", x0 + 0.86, TextNode.ACenter),
                ("exit reached", x0 + 0.99, TextNode.ALeft), ("exposure", x0 + 1.43, TextNode.ACenter)]
        for t_, x, al in cols:
            OnscreenText(parent=root, text=t_, pos=(x, 0.53), scale=0.03, font=fb, fg=(0.65, 0.72, 0.82, 1), align=al)
        term = self.rec["terminal"]
        ticks = [term[m]["tick"] for m in self.methods]
        for i, m in enumerate(self.methods):
            t = term[m]
            y = 0.44 - i * 0.1
            DirectFrame(parent=root, frameColor=hex_to_rgba(self.db.style[m]["color"]), relief=DGG.FLAT, frameSize=(x0 + 0.03, x0 + 0.045, y - 0.02, y + 0.045))
            OnscreenText(parent=root, text=m, pos=(x0 + 0.06, y), scale=0.038, font=fb, fg=(1, 1, 1, 1), align=TextNode.ALeft)
            OnscreenText(parent=root, text=t["outcome"], pos=(x0 + 0.5, y), scale=0.038, font=fb, fg=OUTCOME_COLORS[t["outcome"]], align=TextNode.ALeft)
            tie = " (tie)" if ticks.count(t["tick"]) > 1 else ""
            OnscreenText(parent=root, text=f"t{t['tick']}{tie}", pos=(x0 + 0.86, y), scale=0.036, font=f, fg=(1, 1, 1, 1))
            e = self.rec["exit_names"].get(str(t["cell"][0] * 20 + t["cell"][1]), "-") if t["outcome"] == "Escaped" else "none"
            OnscreenText(parent=root, text=e.replace(" exit", ""), pos=(x0 + 0.99, y), scale=0.034, font=f, fg=(1, 1, 1, 1), align=TextNode.ALeft)
            OnscreenText(parent=root, text=f"{t['exposure']:g}", pos=(x0 + 1.43, y), scale=0.038, font=f, fg=(1, 1, 1, 1))
        self.obs_panel = DirectFrame(parent=root, frameColor=(0.10, 0.14, 0.22, 1), relief=DGG.FLAT, frameSize=(x0 + 0.03, a - 0.08, -0.4, 0.0))
        OnscreenText(parent=self.obs_panel, text="Checked against the frames", pos=(x0 + 0.07, -0.07), scale=0.034, font=fb,
                     fg=(0.95, 0.85, 0.55, 1), align=TextNode.ALeft)
        self.obs_txt = OnscreenText(parent=self.obs_panel, text=self.tl["facts"]["observation"], pos=(x0 + 0.07, -0.15), scale=0.04,
                                    font=f, fg=(1, 1, 1, 1), align=TextNode.ALeft, wordwrap=36, mayChange=True)
        return root

    # ------------------------------------------------------------------ sounds
    def _load_sounds(self):
        if self.app.args.offscreen:
            return
        try:
            for name, path in ensure_sounds(ROOT / "assets" / "audio").items():
                self._sfx[name] = self.app.loader.loadSfx(str(path))
            for ln in self.tl["lines"]:
                if ln.get("voice"):
                    self._voice[ln["id"]] = self.app.loader.loadSfx(ln["voice"])
        except Exception as e:
            print("audio disabled:", e)

    def advance(self, dt):
        if not self.paused:
            self.clock += dt
        st = self.clock - self.delay
        self.render_at(max(0.0, st))
        self._audio(st)

    def toggle_pause(self):
        if self.clock - self.delay > self.duration:
            self.restart()
            return
        self.paused = not self.paused
        if self.paused:
            for s in list(self._sfx.values()) + list(self._voice.values()):
                s.setVolume(0)

    def restart(self):
        self.clock, self.paused = 0.0, False
        for s in list(self._sfx.values()) + list(self._voice.values()):
            s.stop()
        self._playing.clear()

    def destroy(self):
        for s in list(self._sfx.values()) + list(self._voice.values()):
            s.stop()
        self.ov.removeNode()
        self.labels.removeNode()
        self.puff_fire.root.removeNode()
        self.puff_out.root.removeNode()
        for m in self.scene.char_body:
            self.scene.char_body[m].clearTransform()
            self.scene.chars[m].clearTransform()
            self.scene.char_badges[m].setAlphaScale(1)
        self.scene.closure_label_on = True
        self.scene.chars_root.show()
        for n in (self.scene.walls, self.scene.static):
            n.show()
        self.app.iso.set_view(el=ISO_EL)

    def _duck(self, st):
        talking = any(ln["start"] <= st < ln["end"] for ln in self.tl["lines"] if ln.get("voice"))
        return 0.45 if talking else 1.0

    def _audio(self, st):
        if self.paused or not (self._sfx or self._voice):
            return
        duck = self._duck(st)
        for i, c in enumerate(self.cues):
            s = self._sfx.get(c["sound"])
            if s is None:
                continue
            active = c["start"] <= st < c["end"]
            key = ("c", i)
            if active and key not in self._playing:
                s.setLoop(bool(c.get("loop")))
                s.setTime(0)
                s.play()
                self._playing[key] = s
            elif not active and key in self._playing:
                if not any(k != key and v is s for k, v in self._playing.items()):
                    s.stop()
                del self._playing[key]
            if active:
                s.setVolume(c["gain"] * duck * min(1.0, win(st, c["start"], c["end"], c.get("fade_in") or 1e-3, c.get("fade_out") or 1e-3)))
        for ln in self.tl["lines"]:
            v = self._voice.get(ln["id"])
            if v is None:
                continue
            key = ("v", ln["id"])
            if ln["start"] <= st < ln["end"] and key not in self._playing:
                v.setTime(0)
                v.setVolume(1.0)
                v.play()
                self._playing[key] = v

    # ------------------------------------------------------------------ the film
    def tick_at(self, st):
        """Shared tick clock: replay_a covers 0..closure, closure beat freezes, replay_b covers closure..end."""
        a0, a1 = self.B["replay_a"]
        b0, b1 = self.B["replay_b"]
        c = self.cl_tick if self.cl_tick is not None and self.cl_tick < self.end_tick else self.end_tick // 2
        if st < a0:
            return 0.0
        if st < a1:
            t = c * min(1.0, (st - a0) / max(0.1, (a1 - a0) - 0.6))
        elif st < b0:
            t = float(c)
        elif st < b1:
            t = c + (self.end_tick - c) * min(1.0, (st - b0) / max(0.1, (b1 - b0) - 2.6))
        else:
            t = float(self.end_tick)
        if abs(t - round(t)) < 1e-6:
            t = float(round(t))
        return max(0.0, min(float(self.end_tick), t))

    def render_at(self, st):
        sc, scene, iso, B = self.sc, self.scene, self.app.iso, self.B
        inb = lambda k: B[k][0] <= st < B[k][1]
        in_ext, in_fire = inb("exterior"), inb("fire")
        in_world = st >= B["question"][0]
        in_epi = st >= B["epilogue"][0]
        # ---- camera (x, y, z, film, az, margin l, r, t, b)
        fx, fy = self.fire_xy
        sx, sy = self.start_xy
        gx, gy = self.group_xy
        full = (10.0, 10.0, 0.0, 22.5, 45.0, 0, 0, 0, 0)
        setup = (10.0, 10.0, 0.0, 19.0, 45.0, 0, 0.26, 0.02, 0.13)
        agents = (sx, sy, 0.0, 12.0, 45.0, 0, 0.36, 0.02, 0.13)
        rv, av = self.replay_view, self.scene_a_view
        if st < B["fire"][0]:
            keys = [(B["exterior"][0], (8.5, 3.0, 3.0, 26.0, 30.0, 0, 0, 0, 0)), (B["exterior"][1], (10.0, 5.0, 2.5, 21.0, 22.0, 0, 0, 0, 0))]
        elif st < B["question"][0]:
            keys = [(B["fire"][0], (fx, fy, 0.3, 8.5, 45.0, 0, 0, 0, 0)), (B["fire"][1], (fx - 0.5, fy, 0.3, 7.0, 45.0, 0, 0, 0, 0))]
        else:
            q0 = B["question"][0]
            keys = [(q0, (fx - 0.5, fy, 0.3, 7.0, 45.0, 0, 0, 0, 0)), (q0 + 3.5, full),
                    (B["setup"][0], full), (B["setup"][0] + 1.5, setup),
                    (B["agents"][0], setup), (B["agents"][0] + 1.5, agents),
                    (B["label"][0], agents), (B["label"][0] + 2.0, rv),
                    (B["scene_a"][0], rv), (B["scene_a"][0] + 1.6, av),
                    (B["epilogue"][0] + 1.0, av), (B["epilogue"][0] + 7.0, (gx, gy + 0.6, 0.3, 7.0, 45.0, 0, 0, 0.1, 0.12)),
                    (B["epilogue"][1], (gx, gy + 0.5, 0.3, 6.3, 45.0, 0, 0, 0.1, 0.12))]
        x, y, z, film, az, ml, mr, mt, mb = keyframes(st, keys)
        iso.margins = (ml, mr, mt, mb)
        iso.set_view(target=(x, y, z), film_h=film, az=az, el=ISO_EL if not in_ext else 24.0)

        # ---- layers
        scene.exterior.show() if in_ext else scene.exterior.hide()
        for n in (scene.walls, scene.static, scene.hz_floor, scene.hz_smoke, scene.hz_flames):
            n.hide() if in_ext else n.show()
        if in_ext:
            scene.block_np.hide()
        flash = sum(max(0.0, 1 - abs(st - t0) / 0.35) * k for t0, k in self.flashes)
        if in_ext:
            scene.set_lighting(amb=(0.36 + flash, 0.35 + flash * .9, 0.5 + flash * .6), sun=(0.85, 0.55, 0.38))
            self.app.setBackgroundColor(0.16, 0.18, 0.3, 1)
        elif in_fire:
            fl = 1.0 + 0.25 * math.sin(st * 17) + 0.12 * math.sin(st * 31)
            scene.set_lighting(amb=(0.17, 0.17, 0.24), sun=(0.08, 0.08, 0.12), fire=(2.0 * fl, 1.0 * fl, 0.35 * fl))
            scene.fire_light_np.setPos(fx, fy, 1.4)
        else:
            dark = smooth((st - (B["epilogue"][0] + 8)) / 8.0)
            fl = 1.0 + 0.2 * math.sin(st * 13)
            scene.set_lighting(amb=(lerp(0.52, 0.2, dark), lerp(0.52, 0.2, dark), lerp(0.6, 0.28, dark)),
                               sun=(lerp(0.58, 0.12, dark), lerp(0.52, 0.1, dark), lerp(0.46, 0.12, dark)),
                               fire=(0.9 * fl, 0.42 * fl, 0.12 * fl))
            scene.fire_light_np.setPos(fx, fy, 1.6)
            self.app.setBackgroundColor(0.1, 0.12, 0.18, 1)
        self.grade.setAlphaScale(0.16 if (in_ext or in_fire) else (0.04 + 0.14 * smooth((st - B["epilogue"][0]) / 10)))
        self.flash.setAlphaScale(min(0.6, flash * 0.75) if in_ext else 0.0)

        # ---- hazards: recorded schedule at the shared tick (epilogue continues it, story only)
        rt = self.tick_at(st)
        if not in_world or in_fire:
            htick = 0
        elif in_epi:
            htick = int(lerp(self.end_tick, max(self.end_tick, 60), smooth((st - B["epilogue"][0]) / 14.0)))
        elif st < B["replay_a"][0]:
            htick = 0
        else:
            htick = int(math.floor(rt))
        scene.update_hazards(htick, st)
        in_pause = inb("closure")
        if self.cl_tick is not None and scene._closure_nodes:
            ring = scene._closure_nodes[0]
            if in_pause or (B["scene_a"][0] <= st < B["epilogue"][0]):
                ring.show()
                ring.setAlphaScale(0.5 + 0.5 * abs(math.sin(st * 3.5)) if in_pause else 0.75)

        # ---- world labels
        lab_a = win(st, B["setup"][0] + 1.0, B["epilogue"][0], 0.6, 0.6) * (0 if in_ext or in_fire else 1)
        self.lbl_start.setAlphaScale(win(st, B["setup"][0] + 1.0, B["replay_a"][0] + 1.0, 0.6, 0.6))
        self.start_ring.setAlphaScale(lab_a * (0.6 + 0.4 * abs(math.sin(st * 2.5))) if st < B["replay_a"][0] else lab_a * 0.8)
        for n in self.lbl_exits:
            n.setAlphaScale(lab_a)
        if self.lbl_closure is not None:
            self.lbl_closure.setAlphaScale(lab_a)
            if htick >= (self.cl_tick or 0) and st >= B["replay_a"][0]:
                self.lbl_closure.node().setText(f"corridor closed · t{self.cl_tick}")
            else:
                self.lbl_closure.node().setText(f"closes at tick {self.cl_tick}")
        self.labels.show() if in_world and not in_ext else self.labels.hide()

        # ---- characters
        show_chars = in_world and st >= B["setup"][0] + 0.8
        if show_chars:
            scene.chars_root.show()
            overrides = self._epilogue_positions(st) if in_epi else {}
            trails = B["replay_a"][0] <= st < B["epilogue"][0]
            scene.update_agents(rt, self.methods, trails_on=trails, anim_time=st if not in_pause and not inb("scene_a") else 0.0,
                                overrides=overrides)
            pop = smooth((st - B["setup"][0] - 0.8) / 0.8)
            span = (B["agents"][1] - B["agents"][0]) / max(1, len(self.methods))
            for i, m in enumerate(self.methods):
                ch, body = scene.chars[m], scene.char_body[m]
                ch.setScale(1.3)
                body.clearTransform()
                body.setScale(max(0.01, pop))
                ring = scene.char_rings[m]
                if inb("agents"):
                    on = int((st - B["agents"][0]) // span) == i
                    ring.show() if on else ring.hide()
                    ring.setColor(*hex_to_rgba(self.db.style[m]["color"]))
                elif in_pause:
                    ring.show()
                    ring.setColor(*hex_to_rgba(self.db.style[m]["color"]))
                if in_epi and m in self.walk:
                    self._epilogue_pose(st, i, m, ch, body)
        else:
            scene.chars_root.hide()
            scene.trails.getChildren().detach()
            scene.waits.getChildren().detach()

        # ---- cosmetic smoke (never during the recorded replay or results)
        pre = in_world and st < B["setup"][0]
        self.puff_fire.update(st, (1.0 if in_fire else 0.0) + (0.35 if pre else 0.0) + (0.6 if in_epi else 0.0))
        self.puff_out.update(st - B["epilogue"][0], smooth((st - (B["epilogue"][0] + 4)) / 7.0) if in_epi else 0.0)

        # ---- overlays
        fade = max(1.0 - smooth((st - B["exterior"][0]) / 1.0), smooth((st - (B["epilogue"][1] - 3.5)) / 3.5))
        if st >= B["after"][0]:
            fade = 1.0
        self.fade.setAlphaScale(fade)
        vis = 1.0 - fade
        self.title.setAlphaScale(win(st, *B["title"], fi=1.0, fo=1.0))
        self.title_rule.setAlphaScale(win(st, *B["title"], fi=1.0, fo=1.0) * 0.8)
        self.legend.setAlphaScale(win(st, B["setup"][0] + 1.0, B["agents"][0] + 0.3, 0.6, 0.5)
                                  + win(st, B["label"][1], B["scene_a"][0] + 0.5, 0.6, 0.5) * 0.0)
        band = win(st, B["label"][1] - 0.4, B["scene_b"][0] + 0.3, 0.5, 0.4)
        for n in (self.band, self.band_t, self.band_s):
            n.setAlphaScale(band)
        self.lbl_big.setAlphaScale(win(st, *B["label"], 0.5, 0.5))
        self.lbl_sub.setAlphaScale(win(st, *B["label"], 0.5, 0.5))
        self.lbl_band.setAlphaScale(win(st, *B["label"], 0.5, 0.5))
        span = (B["agents"][1] - B["agents"][0]) / max(1, len(self.methods))
        for i, m in enumerate(self.methods):
            self.cards[m].setAlphaScale(win(st, B["agents"][0] + i * span, B["agents"][1] + 0.3, 0.4, 0.5))
        hud_a = win(st, B["replay_a"][0], B["scene_a"][0] + 0.3, 0.4, 0.4)
        self.tick_lbl.setAlphaScale(win(st, B["replay_a"][0], B["scene_b"][0] + 0.3, 0.4, 0.4))
        tick_i = int(math.floor(rt))
        self.tick_lbl.setText(f"tick {tick_i}")
        for m, (fr, l1, l2) in self.hud.items():
            fr.setAlphaScale(hud_a)
            run = sc.runs[m]
            f = run.frame_at(tick_i)
            l1.setText(f"tick {f['tick']} · ({f['x']}, {f['y']}) · {f['action']} · exp {f['exposure']:g}")
            if tick_i >= run.last_tick:
                l2.setText(f"{run.outcome} at tick {run.last_tick}")
                l2.setFg(OUTCOME_COLORS[run.outcome])
            else:
                l2.setText("Moving")
                l2.setFg((0.8, 0.84, 0.9, 1))
        pa = win(st, *B["closure"], 0.3, 0.3)
        self.pause_badge.setAlphaScale(pa)
        self.pause_txt.setAlphaScale(pa)
        ta = win(st, B["scene_a"][0] + 1.0, B["scene_b"][0] + 0.3, 0.6, 0.4)
        self.tableA.setAlphaScale(ta)
        l16 = next((ln for ln in self.tl["lines"] if ln["beat"] == "scene_a" and "{observation}" not in ln["text"] and ln["text"] == self.tl["facts"]["observation"]), None)
        obs_t0 = l16["start"] if l16 else B["scene_a"][0] + 4
        self.obs_panel.setAlphaScale(win(st, obs_t0 - 0.3, B["scene_b"][0] + 0.3, 0.6, 0.4))
        # Scene B: fade in, grow the 'after' bars, pulse PPO's gain
        cb = win(st, B["scene_b"][0], B["team"][1] + 0.3, 0.6, 0.6)
        self.chartB.setAlphaScale(cb)
        ppo_line = next((ln for ln in self.tl["lines"] if ln["beat"] == "scene_b" and "PPO" in ln["text"]), None)
        for agent, nd in self.chart_nodes.items():
            if agent.startswith("PPO") and ppo_line:
                k = win(st, ppo_line["start"], B["scene_b"][1], 0.3, 0.3)
                nd["delta"].setScale(0.04 * 1.05 * (1 + 0.25 * k * abs(math.sin(st * 3))))
        in_team = inb("team")
        self.chartB.setColorScale(1, 1, 1, cb * (0.1 if in_team else 1.0))
        self.dim.setAlphaScale(max(0.65 * win(st, B["scene_b"][0], B["team"][1], 0.6, 0.6), 0.6 * win(st, B["marker"][0], B["marker"][1], 0.5, 0.8)))
        # cards (question + team) and the caption band
        card_line = next((ln for ln in self.tl["lines"] if ln["card"] and ln["beat"] in ("question", "team")
                          and ln["start"] - 0.3 <= st < ln["end"] + PAD + ln["hold"]), None)
        if card_line:
            ca = win(st, card_line["start"] - 0.3, card_line["end"] + PAD + card_line["hold"], 0.3, 0.3)
            head = "Project question" if card_line["beat"] == "question" else (card_line.get("heading") or "")
            body = card_line["text"]
            if card_line["beat"] == "question" and ":" in body:
                body = body.split(":", 1)[1].strip()
                body = body[0].upper() + body[1:]
            self.card_head.setText(head)
            self.card_body.setText(body)
        else:
            ca = 0.0
        for n in (self.card_panel, self.card_head, self.card_body):
            n.setAlphaScale(ca * vis)
        cap = next((ln for ln in self.tl["lines"] if not ln["card"] and ln["start"] - 0.2 <= st < ln["end"] + PAD), None)
        if cap:
            cap_a = win(st, cap["start"] - 0.2, cap["end"] + PAD, 0.2, 0.25)
            self.caption.setText(cap["text"])
        else:
            cap_a = 0.0
        self.caption.setAlphaScale(cap_a * vis)
        self.cap_band.setAlphaScale(cap_a * vis)
        self.marker_big.setAlphaScale(win(st, *B["marker"], 0.6, 0.6))
        self.marker_sub.setAlphaScale(win(st, *B["marker"], 0.6, 0.6))
        tag = win(st, B["marker"][1] - 0.3, B["epilogue"][1], 0.5, 0.01) * vis
        self.tag.setAlphaScale(tag)
        self.tag_band.setAlphaScale(tag)
        bl = next((ln for ln in self.tl["lines"] if ln["beat"] == "after" and ln["start"] - 0.5 <= st < ln["end"] + PAD + ln["hold"]), None)
        if bl:
            self.black_txt.setText(bl["text"])
            self.black_txt.setAlphaScale(win(st, bl["start"] - 0.5, bl["end"] + PAD + bl["hold"], 0.6, 0.5))
        else:
            self.black_txt.setAlphaScale(0)
        e0, e1 = B["end"]
        endl = next((ln for ln in self.tl["lines"] if ln["beat"] == "end"), None)
        self.end2.setText(endl["text"] if endl else "")
        self.end1.setAlphaScale(win(st, e0, e1, 0.8, 1.0))
        self.end2.setAlphaScale(win(st, e0 + 0.5, e1, 0.8, 1.0))

    # ------------------------------------------------------------------ epilogue (story only)
    def _walk_u(self, st, i, m):
        t0 = self.B["epilogue"][0] + 0.6 + 0.45 * i
        dur = max(3.0, min(6.5, self.walk_len[m] / 3.2))
        return t0, dur, smooth((st - t0) / dur)

    def _epilogue_positions(self, st):
        out = {}
        for i, m in enumerate(self.escaped):
            path = self.walk[m]
            _, _, u = self._walk_u(st, i, m)
            segs = list(zip(path, path[1:]))
            lens = [math.dist(a, b) for a, b in segs]
            d = u * sum(lens)
            p = path[-1]
            for (a, b), L in zip(segs, lens):
                if d <= L:
                    k = d / L if L else 1
                    p = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
                    break
                d -= L
            out[m] = p
        return out

    def _epilogue_pose(self, st, i, m, holder, body):
        t0, dur, u = self._walk_u(st, i, m)
        B = self.B
        if t0 < st < t0 + dur:
            path = self.walk[m]
            p1 = self._epilogue_positions(st)[m]
            p2 = self._epilogue_positions(st + 0.05)[m]
            if math.dist(p1, p2) > 1e-4:
                holder.setH(math.degrees(math.atan2(-(p2[0] - p1[0]), p2[1] - p1[1])))
            holder.setZ(0.03 * abs(math.sin(st * 9 + i)))
        elif st >= t0 + dur:
            holder.setH(self.face_h)
            holder.setZ(0)
        kneel = smooth((st - (B["epilogue"][0] + 9.0 + 0.5 * i)) / 1.4)
        lie = smooth((st - (B["epilogue"][0] + 12.0 + 0.6 * i)) / 1.8)
        body.setScale(1, 1, lerp(1.0, 0.62, kneel))
        body.setR(lerp(0.0, 82.0 if i % 2 == 0 else -82.0, lie))
        body.setZ(lerp(0.0, 0.08, lie))
        self.scene.char_badges[m].setAlphaScale(1.0 - kneel)
        self.scene.char_rings[m].hide()
