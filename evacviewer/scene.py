"""Low-poly roofless building cutaway for one replay scenario.

World mapping (checked against the notebook's player, which draws svg x = frame.y, svg y = frame.x):
    frame x = row, frame y = col, cell id = row * 20 + col
    world X = col + 0.5           (East is +X, the 'East' action increases col)
    world Y = (19 - row) + 0.5    (North is +Y, the 'North' action decreases row)
"""
from __future__ import annotations

import math
import random

from panda3d.core import (AmbientLight, ColorBlendAttrib, DirectionalLight, LineSegs, NodePath,
                          PointLight, TextNode, TransparencyAttrib, Vec4)

from .data import BLOCKED, FIRE, GRID, HEAVY, LIGHT, hex_to_rgba
from .geometry import MeshBuilder, mix, shade

# notebook legend colours (section 18/19)
C_WALL_TOP = hex_to_rgba("#3b4a5c")
C_EXIT = hex_to_rgba("#2e9e4f")
C_FIRE = hex_to_rgba("#c62828")
C_HEAVY = hex_to_rgba("#ee9a62")
C_LIGHT = hex_to_rgba("#f3cf9b")
C_BLOCK = hex_to_rgba("#7e57c2")
OUTCOME_COLORS = {"Escaped": hex_to_rgba("#2e9e4f"), "Caught by fire": hex_to_rgba("#d64545"),
                  "Timed out": hex_to_rgba("#9aa3ad"), "Moving": hex_to_rgba("#4c6078")}

C_PLASTER = (0.91, 0.86, 0.76, 1)
C_SKIRT = (0.55, 0.42, 0.32, 1)
C_FLOOR_A = (0.80, 0.64, 0.46, 1)
C_FLOOR_B = (0.76, 0.60, 0.42, 1)
C_FLOOR_GAP = (0.52, 0.38, 0.27, 1)
C_GRASS = (0.47, 0.58, 0.36, 1)
C_ROAD = (0.62, 0.43, 0.33, 1)
C_PAVE = (0.74, 0.70, 0.62, 1)
C_SKIN = (0.80, 0.62, 0.48, 1)
C_HAIR = (0.13, 0.10, 0.09, 1)
C_TROUSER = (0.24, 0.25, 0.30, 1)

H_BACK, H_FRONT, H_IN = 1.05, 0.28, 0.55       # cutaway wall heights
H_FULL = 2.7                                     # exterior (story) wall height
FRONTS = {0: {"s", "e"}, 1: {"s", "w"}, 2: {"n", "w"}, 3: {"n", "e"}}   # camera quadrant -> low walls


def cell_xy(r, c):
    return c + 0.5, (GRID - 1 - r) + 0.5


def door_cell(exit_rc):
    r, c = exit_rc
    if r == 1:
        return (0, c), "n"
    if r == GRID - 2:
        return (GRID - 1, c), "s"
    if c == 1:
        return (r, 0), "w"
    return (r, GRID - 1), "e"


def outer_side(r, c):
    if r == 0:
        return "n"
    if r == GRID - 1:
        return "s"
    if c == 0:
        return "w"
    if c == GRID - 1:
        return "e"
    return None


class BuildingScene:
    def __init__(self, base, db, font=None):
        self.base = base
        self.db = db
        self.font = font
        self.root = base.render.attachNewNode("building")
        self.quadrant = 0
        self.sc = None
        self._hazard_tick = None
        self.debug = {}                  # what is currently drawn - used by the verification script
        self._setup_lights()
        self.ground = self.root.attachNewNode(self._ground())
        self.static = self.root.attachNewNode("static")
        self.walls = self.root.attachNewNode("walls")
        self.exterior = self.root.attachNewNode("exterior")
        self.hz_floor = self.root.attachNewNode("hz_floor")
        self.hz_smoke = self.root.attachNewNode("hz_smoke")
        self.hz_flames = self.root.attachNewNode("hz_flames")
        self.block_np = self.root.attachNewNode("block")
        self.block_hint = self.root.attachNewNode("block_hint")
        self.trails = self.root.attachNewNode("trails")
        self.waits = self.root.attachNewNode("waits")
        self.chars_root = self.root.attachNewNode("chars")
        self.fx = self.root.attachNewNode("fx")
        for np_ in (self.hz_smoke,):
            np_.setTransparency(TransparencyAttrib.MAlpha)
            np_.setDepthWrite(False)
            np_.setBin("transparent", 10)
            np_.setLightOff(1)
        self.hz_flames.setLightOff(1)
        self.hz_floor.setLightOff(1)
        self.trails.setLightOff(1)
        self.waits.setLightOff(1)
        self.chars = {}
        self.char_badges = {}
        self.char_rings = {}
        self.exterior.hide()

    # ------------------------------------------------------------------ lights
    def _setup_lights(self):
        self.amb = AmbientLight("amb")
        self.amb.setColor(Vec4(0.58, 0.58, 0.62, 1))
        self.amb_np = self.root.attachNewNode(self.amb)
        self.sun = DirectionalLight("sun")
        self.sun.setColor(Vec4(0.62, 0.58, 0.52, 1))
        self.sun_np = self.root.attachNewNode(self.sun)
        self.sun_np.setHpr(35, -55, 0)
        self.fire_light = PointLight("fire")
        self.fire_light.setColor(Vec4(0, 0, 0, 1))
        self.fire_light.setAttenuation((1, 0, 0.06))
        self.fire_light_np = self.root.attachNewNode(self.fire_light)
        for l in (self.amb_np, self.sun_np, self.fire_light_np):
            self.root.setLight(l)

    def set_lighting(self, amb=(0.58, 0.58, 0.62), sun=(0.62, 0.58, 0.52), fire=(0, 0, 0)):
        self.amb.setColor(Vec4(*amb, 1))
        self.sun.setColor(Vec4(*sun, 1))
        self.fire_light.setColor(Vec4(*fire, 1))

    # ------------------------------------------------------------------ static
    def _ground(self):
        mb = MeshBuilder("ground")
        mb.flat(-60, -60, 80, 80, -0.03, C_GRASS)
        mb.flat(-60, -6.5, 80, -3.2, -0.02, C_ROAD)            # laterite street along the south side
        mb.flat(-60, -3.2, 80, -0.0, -0.015, C_PAVE)          # pavement / five-foot way
        mb.flat(-60, 20.0, 80, 21.5, -0.015, C_PAVE)          # back lane
        mb.flat(-2.2, -0.2, -0.0, 20.2, -0.015, C_PAVE)
        mb.flat(20.0, -0.2, 22.2, 20.2, -0.015, C_PAVE)
        rng = random.Random(7)
        for _ in range(60):                                  # grass tufts
            x, y = rng.uniform(-30, 50), rng.uniform(-30, 50)
            if -3 < x < 23 and -7 < y < 22:
                continue
            mb.cone(x, y, -0.03, 0.25, 0.18, shade(C_GRASS, 0.8), n=4, rot=rng.random())
        for (x, y) in ((-6.5, -2.0), (27.5, -2.5), (-6.5, 15.0), (27.0, 12.5), (6.0, 26.0)):
            self._palm(mb, x, y, rng)
        for x in (-1.0, 9.5, 21.0):                           # street lamps
            mb.prism(x, -3.6, 0, 3.1, 0.07, 0.05, (0.15, 0.16, 0.17, 1), n=6)
            mb.box(x - 0.18, -3.78, 3.0, x + 0.18, -3.42, 3.35, (0.15, 0.16, 0.17, 1), top=(0.98, 0.88, 0.55, 1))
        return mb.node()

    @staticmethod
    def _palm(mb, x, y, rng):
        trunk = (0.48, 0.38, 0.28, 1)
        h = rng.uniform(4.2, 5.4)
        lean = rng.uniform(-0.6, 0.6)
        segs = 5
        for i in range(segs):
            z0, z1 = h * i / segs, h * (i + 1) / segs
            mb.prism(x + lean * (z0 / h) ** 2, y, z0, z1, 0.22 - 0.02 * i, 0.2 - 0.02 * i, shade(trunk, 1 - 0.05 * i), n=5, cap=False)
        tx, tz = x + lean, h
        leaf = (0.26, 0.47, 0.24, 1)
        for k in range(7):
            a = 2 * math.pi * k / 7 + rng.random() * 0.3
            ex, ey = tx + 1.9 * math.cos(a), y + 1.9 * math.sin(a)
            px, py = -math.sin(a) * 0.35, math.cos(a) * 0.35
            mb.quad((tx, y, tz), (tx + px + 0.9 * math.cos(a), y + py + 0.9 * math.sin(a), tz + 0.35),
                    (ex, ey, tz - 0.7), (tx - px + 0.9 * math.cos(a), y - py + 0.9 * math.sin(a), tz + 0.35), shade(leaf, 0.9 + 0.1 * (k % 2)))
            mb.quad((tx, y, tz), (tx - px + 0.9 * math.cos(a), y - py + 0.9 * math.sin(a), tz + 0.35),
                    (ex, ey, tz - 0.7), (tx + px + 0.9 * math.cos(a), y + py + 0.9 * math.sin(a), tz + 0.35), shade(leaf, 0.75))

    def load(self, sc):
        self.sc = sc
        self._hazard_tick = None
        for n in getattr(self, "_closure_nodes", ()):
            n.removeNode()
        self._closure_nodes = ()
        self.closure_label_on = True
        for n in (self.static, self.walls, self.exterior, self.block_np, self.block_hint):
            n.getChildren().detach()
        self.doors = {door_cell(e)[0]: door_cell(e)[1] for e in sc.exits}
        self._build_floor()
        self._build_walls()
        self._build_blockage()
        self._build_exterior()
        self._build_characters()

    def _build_floor(self):
        sc = self.sc
        mb = MeshBuilder("floor")
        for p in range(GRID * GRID):
            if p in sc.walls:
                continue
            r, c = divmod(p, GRID)
            x, y = cell_xy(r, c)
            mb.flat(x - .5, y - .5, x + .5, y + .5, 0.0, C_FLOOR_GAP)
            col = C_FLOOR_A if (r + c) % 2 == 0 else C_FLOOR_B
            if p in sc.exit_ids:
                col = C_EXIT
            mb.flat(x - .47, y - .47, x + .47, y + .47, 0.004, col)
            if p not in sc.exit_ids:          # plank lines
                for k in (-0.16, 0.16):
                    mb.flat(x - .47, y + k - .006, x + .47, y + k + .006, 0.006, shade(col, 0.85))
        for (r, c) in sc.exits:              # arrows pointing out of the exit
            (dr, dc), side = door_cell((r, c))
            x, y = cell_xy(r, c)
            vx, vy = {"n": (0, 1), "s": (0, -1), "e": (1, 0), "w": (-1, 0)}[side]
            px, py = -vy, vx
            tip = (x + vx * .38, y + vy * .38, .01)
            mb.tri((x - vx * .1 + px * .26, y - vy * .1 + py * .26, .01), (x - vx * .1 - px * .26, y - vy * .1 - py * .26, .01), tip, (1, 1, 1, 1))
            mb.quad((x - vx * .35 - px * .09, y - vy * .35 - py * .09, .01), (x - vx * .1 - px * .09, y - vy * .1 - py * .09, .01),
                    (x - vx * .1 + px * .09, y - vy * .1 + py * .09, .01), (x - vx * .35 + px * .09, y - vy * .35 + py * .09, .01), (1, 1, 1, 1))
        sr, scc = sc.start
        x, y = cell_xy(sr, scc)
        mb.ring(x, y, 0.012, 0.33, 0.42, (1, 1, 1, 0.9))
        self.static.attachNewNode(mb.node())
        # exit signs
        for (r, c) in sc.exits:
            (dr, dc), side = door_cell((r, c))
            x, y = cell_xy(dr, dc)
            tn = TextNode("exit")
            tn.setText("EXIT")
            if self.font:
                tn.setFont(self.font)
            tn.setAlign(TextNode.ACenter)
            tn.setTextColor(1, 1, 1, 1)
            tn.setCardColor(*C_EXIT)
            tn.setCardAsMargin(0.25, 0.25, 0.12, 0.12)
            np_ = self.static.attachNewNode(tn)
            np_.setBin("fixed", 55)
            np_.setDepthTest(False)
            np_.setDepthWrite(False)
            np_.setScale(0.32)
            np_.setPos(x, y, H_BACK + 0.55)
            np_.setBillboardPointEye()
            np_.setLightOff(1)

    def _build_walls(self):
        sc = self.sc
        fronts = FRONTS[self.quadrant]
        mb = MeshBuilder("walls")
        for p in sc.walls:
            r, c = divmod(p, GRID)
            if (r, c) in self.doors:
                continue
            side = outer_side(r, c)
            if side is None:
                h = H_IN
            else:
                corner_sides = {s for s, ok in (("n", r == 0), ("s", r == GRID - 1), ("w", c == 0), ("e", c == GRID - 1)) if ok}
                h = H_FRONT if corner_sides & fronts else H_BACK
            x, y = cell_xy(r, c)
            sides = {"s": shade(C_PLASTER, .92), "n": shade(C_PLASTER, .80), "e": shade(C_PLASTER, 1.0), "w": shade(C_PLASTER, .86)}
            mb.box(x - .5, y - .5, 0, x + .5, y + .5, h, C_PLASTER, top=C_WALL_TOP, sides=sides, skip=("bottom",))
            mb.box(x - .51, y - .51, 0, x + .51, y + .51, 0.08, C_SKIRT, top=C_SKIRT, skip=("bottom", "top"))
        # door frames
        for (r, c), side in self.doors.items():
            x, y = cell_xy(r, c)
            h = H_FRONT if side in fronts else H_BACK
            dark = (0.35, 0.24, 0.16, 1)
            if side in ("n", "s"):
                mb.box(x - .5, y - .5, 0, x - .36, y + .5, h, dark)
                mb.box(x + .36, y - .5, 0, x + .5, y + .5, h, dark)
                if h > 0.6:
                    mb.box(x - .5, y - .5, h - .15, x + .5, y + .5, h, dark)
            else:
                mb.box(x - .5, y - .5, 0, x + .5, y - .36, h, dark)
                mb.box(x - .5, y + .36, 0, x + .5, y + .5, h, dark)
                if h > 0.6:
                    mb.box(x - .5, y - .5, h - .15, x + .5, y + .5, h, dark)
            mb.flat(x - .5, y - .5, x + .5, y + .5, 0.006, shade(C_EXIT, 0.8))
        self.walls.getChildren().detach()
        self.walls.attachNewNode(mb.node())

    def set_quadrant(self, q):
        self.quadrant = q % 4
        if self.sc:
            self._build_walls()

    def _build_blockage(self):
        sc = self.sc
        if sc.block_cell < 0:
            return
        r, c = divmod(sc.block_cell, GRID)
        x, y = cell_xy(r, c)
        mb = MeshBuilder("barrier")
        plank = C_BLOCK
        white = (0.95, 0.95, 0.97, 1)
        mb.flat(x - .48, y - .48, x + .48, y + .48, 0.014, C_BLOCK)
        for dx in (-0.3, 0.3):
            mb.box(x + dx - .05, y - .32, 0, x + dx + .05, y + .32, .55, (0.3, 0.22, 0.4, 1))
        for k, z in enumerate((.28, .5)):
            mb.box(x - .46, y - .07, z - .07, x + .46, y + .07, z + .07, plank if k % 2 == 0 else white)
        mb.box(x - .46, y - .5, 0, x + .46, y + .5, 0.03, shade(C_BLOCK, .7))
        self.block_np.attachNewNode(mb.node())
        ls = LineSegs("hint")
        ls.setThickness(2.5)
        ls.setColor(*C_BLOCK)
        pts = [(x - .45, y - .45), (x + .45, y - .45), (x + .45, y + .45), (x - .45, y + .45)]
        for i in range(4):     # dashed outline: 'closes later'
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % 4]
            for k in range(4):
                u0, u1 = k / 4, k / 4 + 0.14
                ls.moveTo(ax + (bx - ax) * u0, ay + (by - ay) * u0, 0.03)
                ls.drawTo(ax + (bx - ax) * u1, ay + (by - ay) * u1, 0.03)
        self.block_hint.attachNewNode(ls.create())
        self.block_hint.setLightOff(1)
        # closure highlight: pulsing ring + label (shown from the closure tick on)
        hm = MeshBuilder("closure_ring")
        hm.ring(x, y, 0.07, 0.52, 0.64, (0.86, 0.75, 1.0, 1), n=28)
        self.closure_ring = self.block_np.getParent().attachNewNode(hm.node())
        self.closure_ring.setLightOff(1)
        self.closure_ring.setTransparency(TransparencyAttrib.MAlpha)
        self.closure_ring.setPos(0, 0, 0)
        tn = TextNode("closure_lbl")
        tn.setText(f"corridor closed · t{sc.block_tick}")
        if self.font:
            tn.setFont(self.font)
        tn.setAlign(TextNode.ACenter)
        tn.setTextColor(1, 1, 1, 1)
        tn.setCardColor(0.42, 0.28, 0.66, 0.92)
        tn.setCardAsMargin(0.25, 0.25, 0.12, 0.12)
        self.closure_lbl = self.block_np.getParent().attachNewNode(tn)
        self.closure_lbl.setScale(0.28)
        self.closure_lbl.setPos(x, y, 1.15)
        self.closure_lbl.setBillboardPointEye()
        self.closure_lbl.setLightOff(1)
        self.closure_lbl.setBin("fixed", 58)
        self.closure_lbl.setDepthTest(False)
        self.closure_lbl.setDepthWrite(False)
        self._closure_nodes = (self.closure_ring, self.closure_lbl)
        self.closure_ring.hide()
        self.closure_lbl.hide()

    # ------------------------------------------------------------------ exterior (story only)
    def _build_exterior(self):
        """Original period-style two-storey residential block: lime-plastered walls, louvred shutters,
        a covered five-foot way on the street side and a terracotta hip roof."""
        walls = MeshBuilder("ext_walls")
        glow = MeshBuilder("ext_glow")
        lime = (0.93, 0.88, 0.78, 1)
        trim = (0.40, 0.29, 0.21, 1)
        shutter = (0.25, 0.44, 0.37, 1)
        glass = (0.16, 0.19, 0.25, 1)
        lit = (1.0, 0.80, 0.46, 1)
        door = (0.30, 0.19, 0.12, 1)
        H, F = 4.6, 2.3                         # wall height, upper floor level
        rng = random.Random(42)
        walls.box(-0.05, -0.05, 0, 20.05, 20.05, 0.35, (0.60, 0.56, 0.50, 1))
        walls.box(0.02, 0.02, 0.35, 19.98, 19.98, H, lime, top=(0.5, 0.45, 0.4, 1),
                  sides={"s": lime, "n": shade(lime, .8), "e": shade(lime, .94), "w": shade(lime, .86)})
        walls.box(-0.08, -0.08, F - 0.1, 20.08, 20.08, F + 0.06, shade(lime, .78), skip=("bottom", "top"))   # string course
        walls.box(-0.1, -0.1, H - 0.3, 20.1, 20.1, H, trim, skip=("bottom",))                               # cornice

        def opening(side, u, z0, z1, w, mat, shutters=True, sh=None):
            """A window/door on facade `side` centred at u (along the facade)."""
            o = {"s": -0.03, "n": 20.03, "e": 20.03, "w": -0.03}[side]
            def P(a, z, d=0.0):
                if side == "s":
                    return (a, o - d, z)
                if side == "n":
                    return (40 - a if False else a, o + d, z)
                if side == "e":
                    return (o + d, a, z)
                return (o - d, a, z)
            target = glow if mat is lit else walls
            if side in ("s", "w"):
                target.quad(P(u - w, z0), P(u + w, z0), P(u + w, z1), P(u - w, z1), mat) if side == "s" else \
                    target.quad(P(u + w, z0), P(u - w, z0), P(u - w, z1), P(u + w, z1), mat)
            else:
                target.quad(P(u + w, z0), P(u - w, z0), P(u - w, z1), P(u + w, z1), mat) if side == "n" else \
                    target.quad(P(u - w, z0), P(u + w, z0), P(u + w, z1), P(u - w, z1), mat)
            if shutters:
                for sgn in (-1, 1):
                    c = u + sgn * (w + 0.2)
                    col = sh or shutter
                    if side == "s":
                        walls.quad(P(c - .18, z0, .01), P(c + .18, z0, .01), P(c + .18, z1, .01), P(c - .18, z1, .01), col)
                    elif side == "w":
                        walls.quad(P(c + .18, z0, .01), P(c - .18, z0, .01), P(c - .18, z1, .01), P(c + .18, z1, .01), shade(col, .9))
                    elif side == "n":
                        walls.quad(P(c + .18, z0, .01), P(c - .18, z0, .01), P(c - .18, z1, .01), P(c + .18, z1, .01), shade(col, .8))
                    else:
                        walls.quad(P(c - .18, z0, .01), P(c + .18, z0, .01), P(c + .18, z1, .01), P(c - .18, z1, .01), shade(col, .95))

        door_u = {}
        for (r, c), side in self.doors.items():
            door_u.setdefault(side, []).append(c + 0.5 if side in "ns" else (GRID - 1 - r) + 0.5)
        for side in "nsew":
            for k in range(10):
                u = 1.0 + k * 2.0
                is_door = any(abs(u - d) < 1.01 for d in door_u.get(side, []))
                if is_door:
                    opening(side, u, 0.35, 1.95, 0.45, door, shutters=False)
                elif side == "s":
                    opening(side, u, 0.35, 1.95, 0.42, door if k % 2 else glass, shutters=k % 2 == 0)
                else:
                    opening(side, u, 0.85, 1.85, 0.36, lit if rng.random() < 0.3 else glass)
                opening(side, u, F + 0.45, F + 1.65, 0.36, lit if rng.random() < 0.45 else glass)
        # five-foot way along the street (south) side
        for k in range(11):
            x = k * 2.0
            walls.box(x - .17, -2.25, 0.0, x + .17, -1.91, F, lime, top=lime)
            walls.box(x - .24, -2.32, 0.0, x + .24, -1.84, 0.32, (0.6, 0.56, 0.5, 1))
        walls.box(-0.3, -2.45, F, 20.3, 0.0, F + 0.22, trim)
        walls.flat(-0.3, -2.45, 20.3, 0.0, 0.02, (0.70, 0.64, 0.55, 1))
        self.ext_walls = self.exterior.attachNewNode(walls.node())
        g = self.exterior.attachNewNode(glow.node())
        g.setLightOff(1)
        # hip roof
        roof = MeshBuilder("roof")
        roof_t = (0.68, 0.34, 0.22, 1)
        roof_d = (0.50, 0.24, 0.16, 1)
        o, rz, top = 0.6, H, H + 3.0
        a, b, c_, d = (-o, -o, rz), (20 + o, -o, rz), (20 + o, 20 + o, rz), (-o, 20 + o, rz)
        r0, r1 = (6.5, 10.0, top), (13.5, 10.0, top)
        roof.quad(a, b, r1, r0, roof_t)
        roof.quad(c_, d, r0, r1, shade(roof_t, .74))
        roof.tri(b, c_, r1, shade(roof_t, .9))
        roof.tri(d, a, r0, shade(roof_t, .82))
        for i in range(1, 8):
            u = i / 8
            pa = tuple(a[k] + (r0[k] - a[k]) * u for k in range(3))
            pb = tuple(b[k] + (r1[k] - b[k]) * u for k in range(3))
            roof.quad((pa[0], pa[1] - .02, pa[2] + .01), (pb[0], pb[1] - .02, pb[2] + .01),
                      (pb[0], pb[1] + .12, pb[2] + .06), (pa[0], pa[1] + .12, pa[2] + .06), roof_d)
            pa2 = tuple(b[k] + (r1[k] - b[k]) * u for k in range(3))
            pb2 = tuple(c_[k] + (r1[k] - c_[k]) * u for k in range(3))
            roof.quad((pa2[0] + .02, pa2[1], pa2[2] + .01), (pb2[0] + .02, pb2[1], pb2[2] + .01),
                      (pb2[0] - .1, pb2[1], pb2[2] + .06), (pa2[0] - .1, pa2[1], pa2[2] + .06), shade(roof_d, .9))
        roof.box(6.4, 9.85, top - .05, 13.6, 10.15, top + .14, roof_d)
        roof.box(8.2, 12.6, rz + 1.6, 9.0, 13.4, top + 0.5, (0.76, 0.71, 0.63, 1))
        roof.box(14.0, 5.4, rz + 1.0, 14.6, 6.0, top - 0.5, (0.76, 0.71, 0.63, 1))
        self.ext_roof = self.exterior.attachNewNode(roof.node())

    # ------------------------------------------------------------------ characters
    def _person(self, color):
        mb = MeshBuilder("person")
        mb.disc(0, 0, 0.015, 0.26, (0, 0, 0, 0.28), n=12)
        for dx in (-0.07, 0.07):
            mb.box(dx - .045, -.05, 0, dx + .045, .05, .3, C_TROUSER)
        mb.prism(0, 0, .28, .56, .15, .12, color, n=6, top=shade(color, 1.1))
        for dx in (-0.17, 0.17):
            mb.box(dx - .035, -.035, .3, dx + .035, .035, .54, shade(color, .85))
        mb.blob(0, 0, .67, .1, C_SKIN, rz=.11)
        mb.blob(0, -.015, .74, .1, C_HAIR, rz=.05)
        mb.box(-.03, .085, .63, .03, .11, .68, shade(C_SKIN, .8))   # nose -> facing +Y
        return mb.node()

    def _build_characters(self):
        self.chars_root.getChildren().detach()
        self.chars, self.char_badges, self.char_rings, self.char_body = {}, {}, {}, {}
        for m in self.db.methods:
            st = self.db.style[m]
            col = hex_to_rgba(st["color"])
            holder = self.chars_root.attachNewNode(f"char_{m}")
            body = holder.attachNewNode(self._person(col))
            body.setTransparency(TransparencyAttrib.MAlpha)
            ring_mb = MeshBuilder("ring")
            ring_mb.ring(0, 0, 0.02, 0.27, 0.34, (1, 1, 1, 1), n=24)
            ring = holder.attachNewNode(ring_mb.node())
            ring.setLightOff(1)
            ring.hide()
            tn = TextNode(f"badge_{m}")
            tn.setText(st["icon"])
            if self.font:
                tn.setFont(self.font)
            tn.setAlign(TextNode.ACenter)
            tn.setTextColor(1, 1, 1, 1)
            tn.setCardColor(*col)
            tn.setCardAsMargin(0.32, 0.32, 0.18, 0.12)
            badge = holder.attachNewNode(tn)
            badge.setScale(0.26)
            badge.setPos(0, 0, 1.02)
            badge.setBillboardPointEye()
            badge.setLightOff(1)
            badge.setBin("fixed", 60)          # drawn last, card then glyph, no depth fighting
            badge.setDepthTest(False)
            badge.setDepthWrite(False)
            badge.setTransparency(TransparencyAttrib.MAlpha)
            self.chars[m], self.char_badges[m], self.char_rings[m], self.char_body[m] = holder, badge, ring, body
            holder.hide()

    # ------------------------------------------------------------------ dynamic: hazards
    def update_hazards(self, tick, anim_time=0.0, force=False):
        tick = int(tick)
        if tick != self._hazard_tick or force:
            self._hazard_tick = tick
            self._rebuild_hazards(tick)
        # closure highlight: pulses for 3 ticks after the corridor closes, label stays
        if self._closure_nodes:
            sc = self.sc
            active = sc.block_cell >= 0 and self.debug.get("blocked")
            ring, lbl = self._closure_nodes
            if active and tick - sc.block_tick < 3:
                ring.show()
                ring.setAlphaScale(0.45 + 0.55 * abs(math.sin(anim_time * 4.0)))
            else:
                ring.hide()
            lbl.show() if (active and self.closure_label_on) else lbl.hide()
        # flame flicker (cosmetic, deterministic in anim_time)
        s = 1.0 + 0.12 * math.sin(anim_time * 13.0) + 0.06 * math.sin(anim_time * 29.0 + 1.3)
        self.hz_flames.setSz(s)
        show_a = int(anim_time * 8) % 2 == 0
        if self.hz_flames.getNumChildren() == 2:
            a, b = self.hz_flames.getChild(0), self.hz_flames.getChild(1)
            (a.show(), b.hide()) if show_a else (a.hide(), b.show())

    def _rebuild_hazards(self, tick):
        sc = self.sc
        hm = sc.hazard_map(tick)
        floor, smoke = MeshBuilder("hzf"), MeshBuilder("hzs")
        flames = [MeshBuilder("flA"), MeshBuilder("flB")]
        colors = {FIRE: C_FIRE, HEAVY: C_HEAVY, LIGHT: C_LIGHT, BLOCKED: C_BLOCK}
        fire_cells, heavy, light = [], [], []
        for p, h in hm.items():
            r, c = divmod(p, GRID)
            x, y = cell_xy(r, c)
            if h != BLOCKED:
                floor.flat(x - .47, y - .47, x + .47, y + .47, 0.009, colors[h])
            if h == FIRE:
                fire_cells.append(p)
                rng = random.Random(p * 31 + 7)
                for v, fb in enumerate(flames):
                    for k in range(3):
                        fx, fy = x + rng.uniform(-.25, .25), y + rng.uniform(-.25, .25)
                        hh = rng.uniform(.35, .75) * (1.0 if v == 0 else rng.uniform(.75, 1.2))
                        fb.cone(fx, fy, 0.01, hh, rng.uniform(.13, .2), (1.0, .45 + .1 * k, .08, 1), n=4, rot=rng.random())
                        fb.cone(fx, fy, 0.01, hh * .55, .09, (1.0, .86, .3, 1), n=4, rot=rng.random())
                smoke.box(x - .5, y - .5, .05, x + .5, y + .5, .85, (0.22, 0.2, 0.2, 0.26), skip=("bottom",))
            elif h == HEAVY:
                heavy.append(p)
                smoke.box(x - .5, y - .5, .05, x + .5, y + .5, .7, (0.42, 0.39, 0.37, 0.36), skip=("bottom",))
            elif h == LIGHT:
                light.append(p)
                smoke.box(x - .5, y - .5, .05, x + .5, y + .5, .4, (0.72, 0.69, 0.66, 0.2), skip=("bottom",))
        for n in (self.hz_floor, self.hz_smoke, self.hz_flames):
            n.getChildren().detach()
        self.hz_floor.attachNewNode(floor.node())
        self.hz_smoke.attachNewNode(smoke.node())
        for fb in flames:
            self.hz_flames.attachNewNode(fb.node())
        # barrier shown while the closed cell is not burning (fire takes precedence, as in the notebook player)
        blocked = sc.block_cell >= 0 and hm.get(sc.block_cell) == BLOCKED
        (self.block_np.show() if blocked else self.block_np.hide())
        pending = sc.block_cell >= 0 and tick < sc.block_tick
        (self.block_hint.show() if pending else self.block_hint.hide())
        self.debug.update(hazard_tick=tick, fire=sorted(fire_cells), heavy=sorted(heavy), light=sorted(light),
                          blocked=blocked)

    # ------------------------------------------------------------------ dynamic: agents and trails
    def update_agents(self, t, methods, trails_on=True, anim_time=0.0, overrides=None):
        """Place characters at continuous time t (ticks) and redraw trails up to t."""
        sc = self.sc
        overrides = overrides or {}
        self.trails.getChildren().detach()
        self.waits.getChildren().detach()
        visible = [m for m in self.db.methods if m in methods and m in sc.runs]
        for m in self.db.methods:
            if m not in visible:
                self.chars[m].hide()
        # base positions
        pos = {m: sc.runs[m].pos_at(t) for m in visible}
        # overlap handling: tiny offsets only where characters share a spot
        offs_tab = {0: (-0.17, 0.12), 1: (0.17, 0.12), 2: (-0.17, -0.14), 3: (0.17, -0.14)}
        order = {m: i for i, m in enumerate(self.db.methods)}
        offsets, stack = {}, {}
        for m in visible:
            near = [n for n in visible if n != m and abs(pos[n][0] - pos[m][0]) + abs(pos[n][1] - pos[m][1]) < 0.55]
            offsets[m] = offs_tab[order[m] % 4] if near else (0.0, 0.0)
            stack[m] = sum(1 for n in near if order[n] < order[m])      # stacked badges where characters overlap
        lane = {0: (-0.11, 0.07), 1: (0.11, 0.07), 2: (-0.11, -0.09), 3: (0.11, -0.09)}
        self.debug["trails"] = {}
        self.debug["agents"] = {}
        for m in visible:
            run = sc.runs[m]
            col = hex_to_rgba(self.db.style[m]["color"])
            # --- character
            r, c = pos[m]
            x, y = cell_xy(r, c)
            ox, oy = offsets[m]
            holder = self.chars[m]
            if m in overrides:                     # story epilogue moves characters beyond the replay
                x, y, ox, oy = overrides[m][0], overrides[m][1], 0, 0
            holder.show()
            idx = run.index_at(math.floor(t))
            moving = (t < run.last_tick) and any(run.moved(i) for i in (idx + 1,) if i < len(run.frames))
            bob = 0.035 * abs(math.sin(anim_time * 9 + order[m])) if moving and m not in overrides else 0.0
            holder.setPos(x + ox, y + oy, bob)
            self.char_badges[m].setZ(1.02 + 0.42 * (0 if m in overrides else stack[m]))
            # heading: face direction of travel of the next recorded move
            nxt = run.frames[min(idx + 1, len(run.frames) - 1)]
            cur = run.frames[idx]
            dr, dc = nxt["x"] - cur["x"], nxt["y"] - cur["y"]
            if (dr, dc) != (0, 0):
                holder.setH({(-1, 0): 0, (1, 0): 180, (0, 1): -90, (0, -1): 90}[(dr, dc)])
            done = t >= run.last_tick
            ring = self.char_rings[m]
            if done:
                ring.show()
                ring.setColor(*OUTCOME_COLORS[run.outcome])
            else:
                ring.hide()
            body = self.char_body[m]
            if done and run.outcome == "Caught by fire":
                body.setColorScale(0.55, 0.55, 0.55, 1)
            elif done and run.outcome == "Timed out":
                body.setColorScale(0.75, 0.75, 0.78, 1)
            else:
                body.clearColorScale()
            self.debug["agents"][m] = dict(row=r, col=c, index=idx, done=done)
            # --- trail
            pts = run.trail(t)
            self.debug["trails"][m] = pts
            if trails_on and len(pts) >= 2:
                lx, ly = lane[order[m] % 4] if len(visible) > 1 else (0.0, 0.0)
                ls = LineSegs(f"trail_{m}")
                ls.setThickness(max(2.0, self.base.win.getYSize() / 260.0))
                ls.setColor(*col)
                for k, (pr, pc) in enumerate(pts):
                    px, py = cell_xy(pr, pc)
                    (ls.moveTo if k == 0 else ls.drawTo)(px + lx, py + ly, 0.05 + 0.004 * order[m])
                self.trails.attachNewNode(ls.create())
                # waits / repeated cells: small rings where the agent stayed put
                w = run.waits_until(math.floor(t))
                if w:
                    mb = MeshBuilder("waits")
                    for (wr, wc), n in w.items():
                        px, py = cell_xy(wr, wc)
                        rr = 0.12 + 0.03 * min(n, 6)
                        mb.ring(px + lx, py + ly, 0.06, rr - 0.035, rr, col, n=12)
                    self.waits.attachNewNode(mb.node())
        if not trails_on:
            self.debug["trails"] = {m: [] for m in visible}
        self.debug["visible"] = visible
        self.debug["offsets"] = offsets
        self.debug["stack"] = stack

    def clear_dynamic(self):
        for n in (self.trails, self.waits):
            n.getChildren().detach()
        for m in self.chars:
            self.chars[m].hide()
