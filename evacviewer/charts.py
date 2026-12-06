"""Before/after escape-rate chart drawn with DirectGUI (shared by the evidence panel and Story Mode Scene B)."""
from __future__ import annotations

from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectGui import DirectFrame
from direct.gui.OnscreenText import OnscreenText
from panda3d.core import TextNode

from .data import hex_to_rgba

CHART_AGENTS = (("SARSA", "SARSA"), ("RSARSA-inspired", "RSARSA-inspired"), ("DDQN", "DDQN"),
                ("PPO (deterministic)", "PPO"))


def chart_rows(results):
    """[(label, method_id, before, after, delta_pp)] straight from results_v12.json (section 8.1)."""
    rates = results["items"]["escape_rate"]["by_agent"]
    paired = results["items"].get("paired_delta", {}).get("mean_pp", {})
    rows = []
    for agent, mid in CHART_AGENTS:
        a, b = rates[agent]["Part A"]["success_pct"], rates[agent]["Part B"]["success_pct"]
        # change in percentage points as reported by the notebook (mean of per-seed paired deltas, section 8.1);
        # equals the exact difference of the unrounded rates (same 250 scenarios per seed)
        d = paired.get(agent)
        rows.append((agent, mid, a, b, round(d if d is not None else b - a, 2)))
    return rows


def draw_chart(parent, results, styles, font, bold, x0=-1.0, y0=0.5, width=2.0, row_h=0.2, scale=1.0, reveal=None):
    """Directly labelled horizontal before/after bars. Returns {name: nodepath} for animation.
    reveal: optional dict agent -> 0..1 to grow the 'after' bar (Story Mode)."""
    root = parent.attachNewNode("chart")
    label_w = 0.62 * scale
    bar_w = width - label_w - 0.62 * scale
    nodes = {}
    rows = chart_rows(results)
    for i, (agent, mid, a, b, d) in enumerate(rows):
        y = y0 - i * row_h
        col = hex_to_rgba(styles[mid]["color"])
        OnscreenText(parent=root, text=agent, pos=(x0 + label_w - 0.03, y - 0.055 * scale), scale=0.042 * scale, font=bold,
                     fg=col, align=TextNode.ARight)
        DirectFrame(parent=root, frameColor=(1, 1, 1, 0.07), relief=DGG.FLAT,
                    frameSize=(x0 + label_w, x0 + label_w + bar_w, y - row_h * 0.78, y - row_h * 0.06))
        # before (Part A) - pale; after (Part B) - full colour
        DirectFrame(parent=root, frameColor=(col[0], col[1], col[2], 0.35), relief=DGG.FLAT,
                    frameSize=(x0 + label_w, x0 + label_w + bar_w * a / 100, y - row_h * 0.38, y - row_h * 0.1))
        after = DirectFrame(parent=root, frameColor=col, relief=DGG.FLAT,
                            frameSize=(x0 + label_w, x0 + label_w + bar_w * b / 100, y - row_h * 0.74, y - row_h * 0.44))
        OnscreenText(parent=root, text=f"before {a:.2f}%", pos=(x0 + label_w + bar_w * a / 100 + 0.02, y - row_h * 0.33),
                     scale=0.03 * scale, font=font, fg=(0.85, 0.88, 0.93, 1), align=TextNode.ALeft)
        OnscreenText(parent=root, text=f"after {b:.2f}%", pos=(x0 + label_w + bar_w * b / 100 + 0.02, y - row_h * 0.69),
                     scale=0.034 * scale, font=bold, fg=(1, 1, 1, 1), align=TextNode.ALeft)
        dtxt = "unchanged (+0.00 pp)" if abs(d) < 1e-9 else f"{d:+.2f} pp"
        dcol = (0.75, 0.78, 0.84, 1) if abs(d) < 1e-9 else ((0.55, 0.9, 0.6, 1) if d > 0 else (1, 0.6, 0.6, 1))
        nodes[agent] = dict(after=after, delta=OnscreenText(parent=root, text=dtxt, pos=(x0 + width, y - row_h * 0.52),
                                                             scale=0.04 * scale, font=bold, fg=dcol, align=TextNode.ARight))
    # axis ticks 0 / 50 / 100
    for v in (0, 25, 50, 75, 100):
        x = x0 + label_w + bar_w * v / 100
        y = y0 - len(rows) * row_h
        DirectFrame(parent=root, frameColor=(1, 1, 1, 0.25), relief=DGG.FLAT, frameSize=(x - 0.002, x + 0.002, y, y0 - row_h * 0.06))
        OnscreenText(parent=root, text=f"{v}%", pos=(x, y - 0.045 * scale), scale=0.028 * scale, font=font, fg=(0.7, 0.74, 0.8, 1))
    return root, nodes
