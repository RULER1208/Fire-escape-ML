"""'Results & evidence' overlay for live Q&A. Every number is read from data/results_v12.json, which the
exporter extracted from the notebook's displayed tables; each page names its notebook section and cell."""
from __future__ import annotations

from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectGui import DirectButton, DirectFrame
from direct.gui.OnscreenText import OnscreenText
from panda3d.core import TextNode

from .charts import draw_chart

INK = (0.93, 0.95, 0.98, 1)
DIM = (0.66, 0.72, 0.80, 1)
TABS = ("Escape rate", "Failures", "Ensembles", "Tuning", "Limitations")


def limitations(results, demo_rule):
    r = results["items"]["escape_rate"]["by_agent"]
    pd = results["items"]["paired_delta"]
    ppo_seeds = [x for x in pd.get("per_seed", []) if x["agent"] == "PPO (deterministic)"]
    seeds_txt = ", ".join(f"seed {x['seed']}: {x['delta_pp']:+.1f} pp" for x in ppo_seeds)
    return [
        "RSARSA-inspired adds a hand-designed radar score computed from the full map, information the other three "
        "agents do not receive. Its escape rate is not a like-for-like comparison.",
        f"PPO's tuning gain varies strongly by training seed ({seeds_txt}); only three training seeds were used.",
        f"PPO is reported with its deterministic policy (as in the replay): Part B {r['PPO (deterministic)']['Part B']['success_pct']:.2f}%. "
        f"Its stochastic policy scores {r['PPO (stochastic)']['Part B']['success_pct']:.2f}%.",
        f"The video episode is selected ({demo_rule}). It illustrates behaviour; it is not evidence of a success rate.",
        "Exposure is a simulation score (smoke level per tick, in simulation units). The notebook has no medical model, "
        "so it cannot predict injury or death.",
    ]


class EvidencePanel:
    def __init__(self, app, results):
        self.app, self.results = app, results
        a = app.getAspectRatio()
        self.root = DirectFrame(parent=app.aspect2d, frameColor=(0.03, 0.05, 0.08, 0.97), relief=DGG.FLAT,
                                frameSize=(-a + 0.12, a - 0.12, -0.86, 0.86), sortOrder=50)
        self.w = 2 * a - 0.24
        self.x0 = -a + 0.12
        OnscreenText(parent=self.root, text="Results & evidence (V12 notebook)", pos=(self.x0 + 0.06, 0.76), scale=0.055,
                     font=app.font_bold, fg=INK, align=TextNode.ALeft)
        DirectButton(parent=self.root, text="Close ✕", text_font=app.font_bold, text_scale=0.035, text_fg=INK,
                     frameColor=(0.16, 0.22, 0.31, 1), relief=DGG.FLAT, frameSize=(-0.11, 0.11, -0.035, 0.045),
                     pos=(a - 0.26, 0, 0.765), command=self.hide)
        self.tab_btns = {}
        x = self.x0 + 0.06
        for t in TABS:
            w = 0.07 + len(t) * 0.022
            w = 0.08 + len(t) * 0.025
            self.tab_btns[t] = DirectButton(parent=self.root, text=t, text_font=app.font_bold, text_scale=0.034, text_fg=INK,
                                            text_pos=(w / 2, -0.004), frameColor=(0.16, 0.22, 0.31, 1), relief=DGG.FLAT,
                                            frameSize=(0, w, -0.035, 0.045),
                                            pos=(x, 0, 0.64), command=self.show_tab, extraArgs=[t])
            x += w + 0.02
        self.page = None
        self.show_tab(TABS[0])
        self.root.hide()

    def toggle(self):
        self.root.show() if self.root.isHidden() else self.root.hide()

    def hide(self):
        self.root.hide()

    def _txt(self, text, x, y, scale=0.036, bold=False, fg=INK, align=TextNode.ALeft, wrap=None):
        return OnscreenText(parent=self.page, text=text, pos=(x, y), scale=scale, font=self.app.font_bold if bold else self.app.font,
                            fg=fg, align=align, wordwrap=wrap)

    def show_tab(self, name):
        for t, b in self.tab_btns.items():
            b["frameColor"] = (0.30, 0.52, 0.80, 1) if t == name else (0.16, 0.22, 0.31, 1)
        if self.page:
            self.page.removeNode()
        self.page = self.root.attachNewNode("page")
        it = self.results["items"]
        x, y = self.x0 + 0.08, 0.5
        if name == "Escape rate":
            er = it["escape_rate"]
            self._txt("Overall held-out escape rate, before (Part A) and after (Part B) tuning", x, y, 0.042, True)
            draw_chart(self.page, self.results, self.app.db.style, self.app.font, self.app.font_bold,
                       x0=x, y0=y - 0.1, width=self.w - 0.3, row_h=0.2)
            self._txt(er["denominator"]["text"], x, -0.48, 0.036, True, fg=(0.95, 0.85, 0.55, 1))
            self._txt(f"PPO change paired by training seed: mean {it['paired_delta']['mean_pp'].get('PPO (deterministic)', 0):+.2f} pp "
                      f"(section 8.1 per-seed table).", x, -0.55, 0.032, fg=DIM)
            self._txt(f"Source: section {er['section']} · notebook cell {er['cell']} · {self.results['source_notebook']}", x, -0.75, 0.03, fg=DIM)
        elif name == "Failures":
            er = it["escape_rate"]["by_agent"]
            self._txt("How episodes ended (% of 750 evaluations per method per phase)", x, y, 0.042, True)
            cols = ["agent", "phase", "escaped", "caught by fire", "timed out", "mean exposure", "invalid moves", "revisits"]
            xs = [x, x + 0.75, x + 1.08, x + 1.42, x + 1.82, x + 2.18, x + 2.56, x + 2.9]
            for c, cx in zip(cols, xs):
                self._txt(c, cx, y - 0.1, 0.03, True, fg=DIM)
            yy = y - 0.17
            for agent, phases in er.items():
                for ph in ("Part A", "Part B"):
                    v = phases[ph]
                    vals = [agent, ph, f"{v['success_pct']:.2f}", f"{v['fire_pct']:.2f}", f"{v['timeout_pct']:.2f}",
                            f"{v['mean_exposure']:.2f}", f"{v['invalid_moves']:.2f}", f"{v['revisits']:.2f}"]
                    for val, cx in zip(vals, xs):
                        self._txt(val, cx, yy, 0.03)
                    yy -= 0.058
            self._txt(f"Source: section {it['escape_rate']['section']} · cell {it['escape_rate']['cell']}", x, -0.75, 0.03, fg=DIM)
        elif name == "Ensembles":
            en = it["ensembles"]
            self._txt("Ensembles of the three Part B seeds (section 8.2)", x, y, 0.042, True)
            self._txt(en["method"], x, y - 0.07, 0.03, fg=DIM)
            cols = ["agent", "ensemble %", "member mean %", "best member %", "worst member %", "verdict"]
            xs = [x, x + 0.75, x + 1.12, x + 1.55, x + 1.98, x + 2.42]
            for c, cx in zip(cols, xs):
                self._txt(c, cx, y - 0.17, 0.03, True, fg=DIM)
            yy = y - 0.25
            for r in en["rows"]:
                vals = [r["agent"], f"{r['ensemble_success_pct']:.1f}", f"{r['member_mean_pct']:.2f}", f"{r['member_best_pct']:.1f}",
                        f"{r['member_worst_pct']:.1f}", r["verdict"]]
                for val, cx in zip(vals, xs):
                    self._txt(val, cx, yy, 0.032)
                yy -= 0.07
            self._txt(f"Source: notebook cell {en['cell']}", x, -0.75, 0.03, fg=DIM)
        elif name == "Tuning":
            tu = it["tuning"]
            self._txt("Validation-based tuning (section 7); the test set is used only in section 8", x, y, 0.042, True)
            yy = y - 0.09
            for line in tu["procedure"]:
                self._txt("• " + line, x, yy, 0.032, wrap=95)
                yy -= 0.075
            yy -= 0.03
            self._txt(f"Reward / curriculum chosen (7.2): {tu['reward_curriculum']}", x, yy, 0.03, wrap=110)
            yy -= 0.09
            for m, s in tu["search_selection"].items():
                self._txt(f"{m}: search selected {s['selected']} (validation success {s['validation_success_pct']:.1f}%)", x, yy, 0.032)
                yy -= 0.058
            self._txt(f"PPO training duration chosen on validation: {tu['ppo_training_episodes']} episodes", x, yy, 0.032)
            yy -= 0.07
            changed = [f"{r['setting']} {r['baseline']}→{r['selected']}" for r in it["ppo_changes"]["rows"] if r.get("changed") == "True"]
            self._txt("PPO settings changed (8.3): " + ", ".join(changed), x, yy, 0.03, wrap=110)
            self._txt(f"Source cells: {tu['cells']} and {it['ppo_changes']['cell']}", x, -0.75, 0.03, fg=DIM)
        else:
            rule = self.app.db.collections.get("PartB-demo", {}).get("selection", "first test scenario every method escapes")
            self._txt("Limitations to keep in mind", x, y, 0.042, True)
            yy = y - 0.1
            for t in limitations(self.results, rule):
                self._txt("• " + t, x, yy, 0.034, wrap=88)
                yy -= 0.16
