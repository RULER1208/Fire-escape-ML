"""DirectGUI interface for the interactive replay viewer (pure Python, no web stack)."""
from __future__ import annotations

import math

from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectGui import DirectButton, DirectFrame, DirectSlider
from direct.gui.OnscreenText import OnscreenText
from panda3d.core import TextNode

from .data import hex_to_rgba
from .scene import C_BLOCK, C_EXIT, C_FIRE, C_HEAVY, C_LIGHT, C_WALL_TOP, OUTCOME_COLORS

PANEL = (0.07, 0.10, 0.15, 0.86)
PANEL_LINE = (0.25, 0.32, 0.42, 1)
INK = (0.93, 0.95, 0.98, 1)
INK_DIM = (0.62, 0.68, 0.76, 1)
BTN = (0.16, 0.22, 0.31, 1)
BTN_ON = (0.30, 0.52, 0.80, 1)

LEFT_W, RIGHT_W, BOTTOM_H, TOP_H = 0.70, 0.74, 0.24, 0.15
SPEEDS = (0.5, 1.0, 2.0, 4.0)
OUTCOME_SHORT = {"Escaped": "Escaped", "Caught by fire": "Caught", "Timed out": "Timed out"}


def _txt(parent, text, pos, scale=0.042, fg=INK, align=TextNode.ALeft, font=None, wrap=None, mayChange=True):
    return OnscreenText(parent=parent, text=text, pos=pos, scale=scale, fg=fg, align=align, font=font,
                        wordwrap=wrap, mayChange=mayChange)


def _btn(parent, text, pos, cmd, w=0.2, h=0.07, font=None, scale=0.038, extra=None):
    return DirectButton(parent=parent, text=text, text_font=font, text_scale=scale, text_fg=INK,
                        text_pos=(0, -scale * 0.35), frameColor=BTN, relief=DGG.FLAT,
                        frameSize=(-w / 2, w / 2, -h / 2, h / 2), pos=(pos[0], 0, pos[1]),
                        command=cmd, extraArgs=extra or [], pressEffect=1, rolloverSound=None, clickSound=None)


class ReplayUI:
    def __init__(self, app):
        self.app = app
        self.font = app.font
        self.bold = app.font_bold
        b = app
        self.root = b.aspect2d.attachNewNode("ui")
        self._slider_guard = False
        self._build_top(b)
        self._build_left(b)
        self._build_right(b)
        self._build_bottom(b)
        self._build_help(b)

    # ------------------------------------------------------------------ layout
    def _build_top(self, b):
        self.top = DirectFrame(parent=b.a2dTopCenter, frameColor=PANEL, frameSize=(-3, 3, -TOP_H, 0), relief=DGG.FLAT)
        self.top.reparentTo(b.a2dTopCenter)
        tl = b.a2dTopLeft.attachNewNode("tl")
        tl.reparentTo(self.top)
        self.title = _txt(b.a2dTopLeft, "Smoke-aware evacuation · V12 held-out replays", (0.04, -0.06), 0.05, font=self.bold)
        self.subtitle = _txt(b.a2dTopLeft, "", (0.04, -0.115), 0.032, fg=INK_DIM, font=self.font)
        # map legend (top right)
        lg = b.a2dTopRight.attachNewNode("legend")
        items = [("wall", C_WALL_TOP), ("exit", C_EXIT), ("fire", C_FIRE), ("heavy smoke", C_HEAVY),
                 ("light smoke", C_LIGHT), ("closed corridor", C_BLOCK)]
        widths = []
        for name, _ in items:
            tn = TextNode("m"); tn.setFont(self.font) if self.font else None; tn.setText(name)
            widths.append(tn.getWidth() * 0.03)
        x = -0.04 - sum(widths) - 0.095 * len(items)
        for (name, col), w in zip(items, widths):
            DirectFrame(parent=lg, frameColor=col, frameSize=(0, 0.035, 0, 0.035), pos=(x, 0, -0.085), relief=DGG.FLAT)
            _txt(lg, name, (x + 0.047, -0.08), 0.03, font=self.font, mayChange=False)
            x += 0.095 + w
        self.legend = lg

    def _build_left(self, b):
        db = self.app.db
        self.left = DirectFrame(parent=b.a2dTopLeft, frameColor=PANEL, relief=DGG.FLAT,
                                frameSize=(0, LEFT_W, -2.0 + BOTTOM_H, -TOP_H - 0.01))
        _txt(self.left, "Scenario browser", (0.04, -TOP_H - 0.07), 0.045, font=self.bold, mayChange=False)
        self.coll_note = _txt(self.left, "", (0.04, -TOP_H - 0.112), 0.025, fg=INK_DIM, font=self.font)
        self.coll_buttons = {}
        short = {"PartA-full": "Part A", "PartB-full": "Part B", "PartB-demo": "B · demo"}
        w = (LEFT_W - 0.07 - 0.02 * 2) / 3
        for i, cid in enumerate(("PartA-full", "PartB-full", "PartB-demo")):
            ok = cid in db.collections
            btn = _btn(self.left, short[cid], (0.035 + w / 2 + i * (w + 0.02), -TOP_H - 0.165),
                       self.app.select_collection if ok else (lambda *_: None), w=w, h=0.06, font=self.bold, scale=0.03, extra=[cid])
            if not ok:
                btn["text_fg"] = (0.45, 0.5, 0.58, 1)
            self.coll_buttons[cid] = btn
        self.scn_box = self.left.attachNewNode("rows")
        self.scn_buttons = []

    def fill_scenarios(self, cid):
        db = self.app.db
        self.scn_box.getChildren().detach()
        self.scn_buttons = []
        scs = db.in_collection(cid)
        for k, btn in self.coll_buttons.items():
            btn["frameColor"] = BTN_ON if k == cid else BTN
        notes = {"PartA-full": "Before tuning · first test per case · all outcomes",
                 "PartB-full": "After tuning · first test per case · all outcomes",
                 "PartB-demo": "After tuning · SELECTED: all four escape"}
        self.coll_note.setText(notes.get(cid, ""))
        row_h = min(0.128, (2.0 - BOTTOM_H - TOP_H - 0.42) / max(1, len(scs)))
        y0 = -TOP_H - 0.215
        for i, sc in enumerate(scs):
            y = y0 - i * row_h
            btn = DirectButton(parent=self.scn_box, frameColor=BTN, relief=DGG.FLAT, pos=(0.035, 0, y),
                               frameSize=(0, LEFT_W - 0.07, -row_h + 0.012, 0), command=self.app.select_scenario,
                               extraArgs=[sc.id], rolloverSound=None, clickSound=None)
            lab = sc.label + (f"  #{sc.scenario_index}" if sc.scenario_index is not None else "")
            _txt(btn, lab, (0.025, -0.042), 0.032, font=self.bold, mayChange=False)
            cx = 0.025
            for m in db.methods:
                if m not in sc.runs:
                    continue
                run = sc.runs[m]
                chip = DirectFrame(parent=btn, frameColor=OUTCOME_COLORS[run.outcome], relief=DGG.FLAT,
                                   frameSize=(0, 0.142, -0.038, 0), pos=(cx, 0, -0.064))
                DirectFrame(parent=chip, frameColor=hex_to_rgba(db.style[m]["color"]), relief=DGG.FLAT,
                            frameSize=(0, 0.032, -0.038, 0))
                _txt(chip, db.style[m]["icon"], (0.016, -0.029), 0.026, font=self.bold, align=TextNode.ACenter, mayChange=False)
                sh = {"Escaped": f"E t{run.last_tick}", "Caught by fire": f"F t{run.last_tick}", "Timed out": "T/O"}[run.outcome]
                _txt(chip, sh, (0.088, -0.029), 0.025, font=self.font, align=TextNode.ACenter, mayChange=False)
                cx += 0.152
            self.scn_buttons.append((sc.id, btn))
        tot = {"Escaped": 0, "Caught by fire": 0, "Timed out": 0}
        for sc in scs:
            for r in sc.runs.values():
                tot[r.outcome] += 1
        ky = -2.0 + BOTTOM_H + 0.12
        for k, lab in (("Escaped", "E = Escaped"), ("Caught by fire", "F = Caught by fire"), ("Timed out", "T/O = Timed out")):
            DirectFrame(parent=self.scn_box, frameColor=OUTCOME_COLORS[k], relief=DGG.FLAT, frameSize=(0, 0.03, 0, 0.03), pos=(0.04, 0, ky))
            _txt(self.scn_box, f"{lab} ({tot[k]})", (0.08, ky + 0.005), 0.026, font=self.font, mayChange=False)
            ky -= 0.04

    def _build_right(self, b):
        db = self.app.db
        self.right = DirectFrame(parent=b.a2dTopRight, frameColor=PANEL, relief=DGG.FLAT,
                                 frameSize=(-RIGHT_W, 0, -2.0 + BOTTOM_H, -TOP_H - 0.01))
        x0 = -RIGHT_W + 0.04
        _txt(self.right, "Agents", (x0, -TOP_H - 0.07), 0.045, font=self.bold, mayChange=False)
        self.b_metrics = _btn(self.right, "More metrics", (-0.2, -TOP_H - 0.06), self.toggle_metrics, w=0.3, h=0.06, font=self.bold, scale=0.03)
        self._build_metrics(b)
        self.method_buttons = {}
        opts = db.methods + ["All"]
        for i, m in enumerate(opts):
            col, row = i % 2, i // 2
            w = (RIGHT_W - 0.1) / 2
            x = x0 + col * (w + 0.02) + w / 2
            y = -TOP_H - 0.13 - row * 0.08
            label = db.style[m]["short"] if m in db.style else "All four"
            if m == "All":
                x = x0 + (RIGHT_W - 0.08) / 2
                w = RIGHT_W - 0.08
            btn = _btn(self.right, label, (x, y), self.app.select_methods, w=w, h=0.07, font=self.bold, scale=0.034, extra=[m])
            if m in db.style:
                DirectFrame(parent=btn, frameColor=hex_to_rgba(db.style[m]["color"]), relief=DGG.FLAT,
                            frameSize=(-w / 2, -w / 2 + 0.018, -0.035, 0.035))
            self.method_buttons[m] = btn
        # status cards
        self.cards = {}
        cy = -TOP_H - 0.39
        for m in db.methods:
            card = DirectFrame(parent=self.right, frameColor=(0.11, 0.15, 0.21, 0.95), relief=DGG.FLAT,
                               frameSize=(0, RIGHT_W - 0.08, -0.262, 0), pos=(x0, 0, cy))
            DirectFrame(parent=card, frameColor=hex_to_rgba(db.style[m]["color"]), relief=DGG.FLAT, frameSize=(0, 0.022, -0.262, 0))
            name = _txt(card, f"{db.style[m]['icon']}  {m}", (0.045, -0.047), 0.035, font=self.bold)
            l1 = _txt(card, "", (0.045, -0.095), 0.03, font=self.font)
            la = _txt(card, "", (0.045, -0.139), 0.03, font=self.font)
            l2 = _txt(card, "", (0.045, -0.183), 0.03, font=self.font)
            l3 = _txt(card, "", (0.045, -0.235), 0.031, font=self.bold)
            self.cards[m] = (card, name, l1, la, l2, l3)
            cy -= 0.272

    def _build_metrics(self, b):
        db = self.app.db
        n = len(db.methods)
        self.metrics = DirectFrame(parent=b.a2dTopRight, frameColor=(0.05, 0.08, 0.12, 0.96), relief=DGG.FLAT,
                                   frameSize=(-RIGHT_W - 1.82, -RIGHT_W - 0.02, -TOP_H - 0.13 - 0.075 * (n + 2), -TOP_H - 0.01))
        _txt(self.metrics, "Metrics at the current tick  (final value)", (-RIGHT_W - 1.76, -TOP_H - 0.06), 0.032, font=self.bold, mayChange=False)
        cols = ["", "steps", "reward", "invalid", "revisits", "smoke ticks", "exposure", "exit reached"]
        self.mx = [-RIGHT_W - 1.76, -RIGHT_W - 1.36, -RIGHT_W - 1.17, -RIGHT_W - 0.98, -RIGHT_W - 0.82, -RIGHT_W - 0.66, -RIGHT_W - 0.48, -RIGHT_W - 0.36]
        for c, x in zip(cols, self.mx):
            _txt(self.metrics, c, (x, -TOP_H - 0.115), 0.026, fg=INK_DIM, font=self.bold, align=TextNode.ALeft if not c or c == "exit reached" else TextNode.ACenter, mayChange=False)
        self.mrows = {}
        for i, m in enumerate(db.methods):
            y = -TOP_H - 0.18 - i * 0.075
            DirectFrame(parent=self.metrics, frameColor=hex_to_rgba(db.style[m]["color"]), relief=DGG.FLAT,
                        frameSize=(self.mx[0] - 0.025, self.mx[0] - 0.012, y - 0.015, y + 0.035))
            self.mrows[m] = [_txt(self.metrics, "", (x, y), 0.028, font=self.bold if k == 0 else self.font,
                                  align=TextNode.ALeft if k in (0, 7) else TextNode.ACenter) for k, x in enumerate(self.mx)]
        _txt(self.metrics, "invalid = action that left the agent in place · revisits = move back into a visited cell · "
             "smoke ticks = steps with exposure > 0", (-RIGHT_W - 1.76, -TOP_H - 0.13 - 0.075 * (n + 1.2)), 0.022, fg=INK_DIM,
             font=self.font, mayChange=False)
        self.metrics.hide()

    def toggle_metrics(self):
        self.metrics.show() if self.metrics.isHidden() else self.metrics.hide()

    def _build_bottom(self, b):
        self.bottom = DirectFrame(parent=b.a2dBottomCenter, frameColor=PANEL, relief=DGG.FLAT, frameSize=(-3, 3, 0, BOTTOM_H))
        bl, br = b.a2dBottomLeft, b.a2dBottomRight
        aspect = b.getAspectRatio()
        y1, y = 0.178, 0.072
        # row 1: timeline scrubber across the full width + tick label
        width = 2 * aspect - 0.62
        self.slider = DirectSlider(parent=bl, range=(0, 80), value=0, pageSize=1,
                                   frameSize=(0, width, -0.011, 0.011), frameColor=(0.3, 0.38, 0.5, 1),
                                   thumb_frameSize=(-0.016, 0.016, -0.036, 0.036), thumb_frameColor=(0.9, 0.93, 0.98, 1),
                                   thumb_relief=DGG.FLAT, relief=DGG.FLAT, pos=(0.06, 0, y1), command=self._on_slider)
        self.tick_lbl = _txt(br, "tick 0 / 0", (-0.06, y1 - 0.014), 0.04, font=self.bold, align=TextNode.ARight)
        self.slider_x0, self.slider_w, self.slider_y = 0.06, width, y1
        self.marks = bl.attachNewNode("marks")
        # row 2: transport | speed | toggles
        x = 0.06
        self.b_restart = _btn(bl, "Restart", (x + 0.1, y), self.app.restart_replay, w=0.2, font=self.bold)
        self.b_back = _btn(bl, "< Tick", (x + 0.315, y), self.app.step_tick, w=0.17, font=self.bold, extra=[-1])
        self.b_play = _btn(bl, "Play", (x + 0.53, y), self.app.toggle_play, w=0.22, font=self.bold)
        self.b_fwd = _btn(bl, "Tick >", (x + 0.745, y), self.app.step_tick, w=0.17, font=self.bold, extra=[1])
        _txt(bl, "Speed", (x + 0.9, y - 0.012), 0.034, fg=INK_DIM, font=self.font, mayChange=False)
        self.speed_buttons = {}
        sx = x + 1.08
        for s_ in SPEEDS:
            lab = ("½" if s_ == 0.5 else str(int(s_))) + "×"
            self.speed_buttons[s_] = _btn(bl, lab, (sx, y), self.app.set_speed, w=0.11, font=self.bold, extra=[s_])
            sx += 0.125
        self.b_evid = _btn(br, "Evidence", (-1.31, y), self.app.toggle_evidence, w=0.25, font=self.bold)
        self.b_trails = _btn(br, "Trails: on", (-1.02, y), self.app.toggle_trails, w=0.25, font=self.bold)
        self.b_rot = _btn(br, "Rotate view", (-0.71, y), self.app.rotate_view, w=0.27, font=self.bold, extra=[1])
        self.b_story = _btn(br, "Story Mode", (-0.39, y), self.app.start_story, w=0.27, font=self.bold)
        self.b_help = _btn(br, "?", (-0.14, y), self.toggle_help, w=0.09, font=self.bold)

    def _build_help(self, b):
        self.help = DirectFrame(parent=b.aspect2d, frameColor=(0.03, 0.05, 0.08, 0.94), relief=DGG.FLAT,
                                frameSize=(-0.9, 0.9, -0.55, 0.55))
        lines = ["Keyboard",
                 "Space  play / pause          R  restart",
                 "Left / Right  step one tick   [ ]  slower / faster",
                 "1-4  single method   5 or A  all four   T  trails",
                 "Mouse wheel  zoom   Right-drag  pan   Q / E  rotate",
                 "S  Story Mode   Esc  leave Story Mode   F11  fullscreen",
                 "",
                 "Everything shown is replayed from data/replays.json:",
                 "agent cells are the recorded frames; fire, smoke and the",
                 "closure are rebuilt from the scenario's stored arrival ticks."]
        for i, l in enumerate(lines):
            _txt(self.help, l, (-0.82, 0.45 - i * 0.085), 0.04 if i == 0 else 0.034, font=self.bold if i == 0 else self.font, mayChange=False)
        self.help.hide()

    def toggle_help(self):
        self.help.show() if self.help.isHidden() else self.help.hide()

    # ------------------------------------------------------------------ updates
    def _on_slider(self):
        if self._slider_guard:
            return
        self.app.scrub_to(round(self.slider["value"]))

    def set_scenario(self, sc, end_tick):
        p = self.app.db.provenance
        idx = sc.raw.get("scenario_index")
        seed = sc.raw.get("training_seed")
        coll = self.app.db.collections.get(sc.collection, {}).get("label")
        bits = [coll, sc.map_name, sc.issue_label, f"test scenario #{idx}" if idx is not None else None,
                f"training seed {seed}" if seed is not None else None,
                f"PPO {p.get('ppo_evaluation_mode')}, others {p.get('other_methods_evaluation_mode')}",
                f"{p.get('notebook_version') or ''} {p.get('profile') or ''}".strip()]
        self.subtitle.setText(" · ".join(b for b in bits if b))
        for sid, btn in self.scn_buttons:
            btn["frameColor"] = BTN_ON if sid == sc.id else BTN
        self.set_end(end_tick)

    def set_end(self, end_tick):
        self._slider_guard = True
        self.slider["range"] = (0, max(1, end_tick))
        self._slider_guard = False
        self.draw_marks(end_tick)

    def draw_marks(self, end_tick):
        """Timeline event marks: corridor closure (purple) and each shown method's terminal tick (its colour)."""
        self.marks.getChildren().detach()
        sc, db = self.app.sc, self.app.db
        if sc is None:
            return
        end = max(1, end_tick)
        def mark(t, col, h=0.03, label=None):
            if 0 <= t <= end:
                x = self.slider_x0 + self.slider_w * t / end
                DirectFrame(parent=self.marks, frameColor=col, relief=DGG.FLAT, frameSize=(x - 0.006, x + 0.006, self.slider_y + 0.016, self.slider_y + 0.016 + h))
                if label:
                    _txt(self.marks, label, (x, self.slider_y + 0.055), 0.024, fg=col, font=self.bold, align=TextNode.ACenter, mayChange=False)
        if sc.block_cell >= 0 and sc.block_tick >= 0:
            mark(sc.block_tick, (0.62, 0.45, 0.95, 1), 0.035, f"closure t{sc.block_tick}")
        for m in self.app.methods:
            if m in sc.runs:
                mark(sc.runs[m].last_tick, hex_to_rgba(db.style[m]["color"]), 0.022)

    def set_methods(self, selected, all_mode):
        for m, btn in self.method_buttons.items():
            on = (m == "All" and all_mode) or (not all_mode and m in selected)
            btn["frameColor"] = BTN_ON if on else BTN
        for m, (card, *_rest) in self.cards.items():
            card.setAlphaScale(1.0 if m in selected else 0.35)

    def refresh(self, t, end_tick, playing, speed, trails_on):
        ctl = self.app
        sc = ctl.sc
        tick = int(math.floor(t))
        self._slider_guard = True
        self.slider["value"] = t
        self._slider_guard = False
        self.tick_lbl.setText(f"tick {tick} / {end_tick}")
        self.b_play["text"] = "Pause" if playing else "Play"
        for s, btn in self.speed_buttons.items():
            btn["frameColor"] = BTN_ON if abs(s - speed) < 1e-6 else BTN
        self.b_trails["text"] = "Trails: on" if trails_on else "Trails: off"
        if not self.metrics.isHidden():
            for m, cells in self.mrows.items():
                if m not in sc.runs:
                    for c in cells:
                        c.setText("")
                    continue
                run = sc.runs[m]
                now, fin = run.metrics_until(tick), run.metrics_until(run.last_tick)
                ex = (f"({fin['cell'][0]}, {fin['cell'][1]})" if run.outcome == "Escaped" else "none") + ("" if tick >= run.last_tick else " later")
                vals = [m, f"{now['steps']} ({fin['steps']})", f"{now['reward']:g} ({fin['reward']:g})",
                        f"{now['invalid_moves']} ({fin['invalid_moves']})", f"{now['revisits']} ({fin['revisits']})",
                        f"{now['smoke_ticks']} ({fin['smoke_ticks']})", f"{now['exposure']:g} ({fin['exposure']:g})", ex]
                for c, v in zip(cells, vals):
                    c.setText(v)
                    c.setAlphaScale(1.0 if m in ctl.methods else 0.4)
        for m, (card, name, l1, la, l2, l3) in self.cards.items():
            if m not in sc.runs:
                l1.setText("no replay"); la.setText(""); l2.setText(""); l3.setText("")
                continue
            run = sc.runs[m]
            idx = run.index_at(tick)
            f = run.frames[idx]
            act = f["action"]
            if idx > 0 and not run.moved(idx):
                act += " (no move)"
            done = tick >= run.last_tick
            l1.setText(f"tick {f['tick']}  ·  cell (row {f['x']}, col {f['y']})")
            la.setText(f"action  {act}")
            l2.setText(f"exposure {f['exposure']:g} (sim. units)  ·  reward {f['reward']:g}")
            if done:
                l3.setText(f"{run.outcome} at tick {run.last_tick}")
                l3.setFg(OUTCOME_COLORS[run.outcome])
            else:
                l3.setText(f"Moving  (ends: {OUTCOME_SHORT[run.outcome]} t{run.last_tick})")
                l3.setFg(INK_DIM)

    def show(self):
        for n in (self.top, self.left, self.right, self.bottom, self.title, self.subtitle, self.legend, self.slider):
            n.show()
        for n in (self.app.a2dBottomLeft, self.app.a2dBottomRight):
            for c in n.getChildren():
                c.show()

    def hide(self):
        for n in (self.top, self.left, self.right, self.bottom, self.title, self.subtitle, self.legend, self.slider, self.help, self.metrics):
            n.hide()
        for n in (self.app.a2dBottomLeft, self.app.a2dBottomRight):
            for c in n.getChildren():
                c.hide()
