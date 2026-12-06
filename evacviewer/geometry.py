"""Tiny procedural low-poly mesh builder (flat-shaded, vertex-coloured)."""
from __future__ import annotations

import math

from panda3d.core import (Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat,
                          GeomVertexWriter, Vec3)


class MeshBuilder:
    def __init__(self, name="mesh"):
        self.name = name
        self.v = []      # (x, y, z, nx, ny, nz, r, g, b, a)
        self.tris = []

    # ---------- primitives ----------
    def tri(self, p0, p1, p2, color):
        a, b, c = Vec3(*p0), Vec3(*p1), Vec3(*p2)
        n = (b - a).cross(c - a)
        if n.length() > 1e-9:
            n.normalize()
        base = len(self.v)
        for p in (a, b, c):
            self.v.append((p.x, p.y, p.z, n.x, n.y, n.z) + tuple(color))
        self.tris.append((base, base + 1, base + 2))

    def quad(self, p0, p1, p2, p3, color):
        """Counter-clockwise when seen from the front."""
        self.tri(p0, p1, p2, color)
        self.tri(p0, p2, p3, color)

    def box(self, x0, y0, z0, x1, y1, z1, color, top=None, sides=None, skip=()):
        top = top or color
        s = sides or {}
        if "top" not in skip:
            self.quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), top)
        if "bottom" not in skip:
            self.quad((x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0), color)
        if "s" not in skip:
            self.quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), s.get("s", color))
        if "n" not in skip:
            self.quad((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1), s.get("n", color))
        if "e" not in skip:
            self.quad((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), s.get("e", color))
        if "w" not in skip:
            self.quad((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1), s.get("w", color))

    def flat(self, x0, y0, x1, y1, z, color):
        self.quad((x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z), color)

    def prism(self, cx, cy, z0, z1, r0, r1, color, n=6, top=None, rot=0.0, cap=True):
        """n-sided (tapered) prism / cone frustum."""
        pts = [(math.cos(rot + 2 * math.pi * i / n), math.sin(rot + 2 * math.pi * i / n)) for i in range(n)]
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            self.quad((cx + a[0] * r0, cy + a[1] * r0, z0), (cx + b[0] * r0, cy + b[1] * r0, z0),
                      (cx + b[0] * r1, cy + b[1] * r1, z1), (cx + a[0] * r1, cy + a[1] * r1, z1), color)
            if cap and r1 > 1e-6:
                self.tri((cx, cy, z1), (cx + a[0] * r1, cy + a[1] * r1, z1), (cx + b[0] * r1, cy + b[1] * r1, z1), top or color)

    def cone(self, cx, cy, z0, z1, r, color, n=5, rot=0.0):
        pts = [(math.cos(rot + 2 * math.pi * i / n), math.sin(rot + 2 * math.pi * i / n)) for i in range(n)]
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            self.tri((cx + a[0] * r, cy + a[1] * r, z0), (cx + b[0] * r, cy + b[1] * r, z0), (cx, cy, z1), color)

    def disc(self, cx, cy, z, r, color, n=16):
        for i in range(n):
            a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
            self.tri((cx, cy, z), (cx + r * math.cos(a0), cy + r * math.sin(a0), z),
                     (cx + r * math.cos(a1), cy + r * math.sin(a1), z), color)

    def ring(self, cx, cy, z, r0, r1, color, n=20):
        for i in range(n):
            a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
            c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
            self.quad((cx + r0 * c0, cy + r0 * s0, z), (cx + r1 * c0, cy + r1 * s0, z),
                      (cx + r1 * c1, cy + r1 * s1, z), (cx + r0 * c1, cy + r0 * s1, z), color)

    def blob(self, cx, cy, cz, r, color, rz=None):
        """Low-poly 'sphere' (octahedron subdivided once)."""
        rz = r if rz is None else rz
        top, bot = (cx, cy, cz + rz), (cx, cy, cz - rz)
        ring = [(cx + r * math.cos(a), cy + r * math.sin(a), cz) for a in [2 * math.pi * i / 6 for i in range(6)]]
        up = [(cx + .62 * r * math.cos(a), cy + .62 * r * math.sin(a), cz + .72 * rz) for a in [2 * math.pi * (i + .5) / 6 for i in range(6)]]
        dn = [(cx + .62 * r * math.cos(a), cy + .62 * r * math.sin(a), cz - .72 * rz) for a in [2 * math.pi * (i + .5) / 6 for i in range(6)]]
        for i in range(6):
            j = (i + 1) % 6
            self.tri(ring[i], ring[j], up[i], color)
            self.tri(up[i], ring[j], up[j], color)
            self.tri(up[i], up[j], top, color)
            self.tri(ring[j], ring[i], dn[i], color)
            self.tri(ring[j], dn[i], dn[j], color)
            self.tri(dn[j], dn[i], bot, color)

    # ---------- output ----------
    def node(self) -> GeomNode:
        fmt = GeomVertexFormat.getV3n3c4()
        vdata = GeomVertexData(self.name, fmt, Geom.UHStatic)
        vdata.setNumRows(len(self.v))
        vw, nw, cw = GeomVertexWriter(vdata, "vertex"), GeomVertexWriter(vdata, "normal"), GeomVertexWriter(vdata, "color")
        for x, y, z, nx, ny, nz, r, g, b, a in self.v:
            vw.addData3(x, y, z)
            nw.addData3(nx, ny, nz)
            cw.addData4(r, g, b, a)
        prim = GeomTriangles(Geom.UHStatic)
        for a, b, c in self.tris:
            prim.addVertices(a, b, c)
        geom = Geom(vdata)
        if self.tris:
            geom.addPrimitive(prim)
        gn = GeomNode(self.name)
        gn.addGeom(geom)
        return gn


def shade(color, f):
    return (min(1, color[0] * f), min(1, color[1] * f), min(1, color[2] * f), color[3] if len(color) > 3 else 1.0)


def mix(a, b, u):
    return tuple(a[i] + (b[i] - a[i]) * u for i in range(4))
