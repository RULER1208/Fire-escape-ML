"""Orthographic isometric camera with optional off-centre framing (for side panels)."""
from __future__ import annotations

import math

from panda3d.core import OrthographicLens, Point3, Vec3

ISO_EL = math.degrees(math.atan(1 / math.sqrt(2)))     # 35.264 deg: true isometric


class IsoCamera:
    def __init__(self, base):
        self.base = base
        self.lens = OrthographicLens()
        self.lens.setNearFar(1, 400)
        base.cam.node().setLens(self.lens)
        self.target = Point3(10, 10, 0)
        self.film_h = 24.0
        self.az = 45.0
        self.el = ISO_EL
        self.margins = (0.0, 0.0, 0.0, 0.0)    # left, right, top, bottom as fraction of window
        self.apply()

    def aspect(self):
        w, h = self.base.win.getXSize(), self.base.win.getYSize()
        return w / max(1, h)

    def set_margins(self, left=0.0, right=0.0, top=0.0, bottom=0.0):
        self.margins = (left, right, top, bottom)
        self.apply()

    def set_view(self, target=None, film_h=None, az=None, el=None):
        if target is not None:
            self.target = Point3(*target)
        if film_h is not None:
            self.film_h = film_h
        if az is not None:
            self.az = az
        if el is not None:
            self.el = el
        self.apply()

    def apply(self):
        a = self.aspect()
        l, r, t, b = self.margins
        free_w, free_h = 1 - l - r, 1 - t - b
        # film covers the whole window; scale so the free region shows film_h units vertically
        fh = self.film_h / max(0.2, free_h)
        fw = fh * a
        self.lens.setFilmSize(fw, fh)
        # shift so the target appears in the centre of the free region
        cx = (l - r) / 2          # fraction of window width the free-region centre is right of centre
        cy = (b - t) / 2
        self.lens.setFilmOffset(-cx * fw, -cy * fh)
        az, el = math.radians(self.az), math.radians(self.el)
        d = 150.0
        off = Vec3(math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)) * d
        cam = self.base.camera
        cam.setPos(self.target + off)
        cam.lookAt(self.target, Vec3(0, 0, 1))

    def quadrant(self):
        """0: from SE, 1: from SW, 2: from NW, 3: from NE (decides which walls are cut low)."""
        a = (45 - self.az) % 360
        return int(((a + 45) % 360) // 90)
