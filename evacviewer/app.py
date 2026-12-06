"""Panda3D application: interactive replay viewer + Story Mode + optional native MP4 export."""
from __future__ import annotations

import math
import sys
from pathlib import Path

from panda3d.core import loadPrcFileData

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
BASE_TPS = 3.0            # ticks per second at 1x


def configure(args):
    w, h = args.size
    prc = [f"win-size {w} {h}", "window-title Smoke-aware evacuation replays (Panda3D)",
           "sync-video 1", "framebuffer-multisample 1", f"multisamples {args.msaa}",
           "text-minfilter linear_mipmap_linear", "text-magfilter linear", "text-pixels-per-unit 64",
           "notify-level-device fatal", "notify-level-display error", "show-frame-rate-meter 0",
           "textures-power-2 none"]
    if args.fullscreen:
        prc.append("fullscreen 1")
    if args.offscreen:
        prc += ["window-type offscreen", "audio-library-name null", "sync-video 0"]
    loadPrcFileData("", "\n".join(prc))


def build_app(args):
    configure(args)
    from direct.showbase.ShowBase import ShowBase
    from panda3d.core import WindowProperties

    from .camera import ISO_EL, IsoCamera
    from .data import load_replays
    from .scene import BuildingScene
    from .ui import BOTTOM_H, LEFT_W, RIGHT_W, TOP_H, ReplayUI

    class EvacApp(ShowBase):
        def __init__(self):
            ShowBase.__init__(self)
            self.args = args
            self.disableMouse()
            self.setBackgroundColor(0.42, 0.55, 0.66, 1)
            self.db = load_replays(args.data)
            self.font = self._font("DejaVuSans.ttf")
            self.font_bold = self._font("DejaVuSans-Bold.ttf")
            self.font_serif = self._font("DejaVuSerif.ttf")
            self.font_serif_i = self._font("DejaVuSerif-Italic.ttf")
            self.scene = BuildingScene(self, self.db, self.font_bold)
            self.iso = IsoCamera(self)
            self.sc = None
            self.methods = list(self.db.methods)
            self.all_mode = True
            self.t = 0.0
            self.playing = False
            self.speed = 1.0
            self.trails_on = True
            self.anim_time = 0.0
            self.story = None
            self.ui = None
            if not args.story_only:
                self.ui = ReplayUI(self)
                self._ui_margins()
            self.results = None
            rp = Path(args.results)
            if rp.exists():
                import json as _json
                self.results = _json.loads(rp.read_text(encoding="utf-8"))
            self.evidence = None
            if args.scenario:
                first = self.db.find(args.scenario)
                self.collection = first.collection
            else:
                self.collection = args.collection if args.collection in self.db.collections else (
                    "PartB-demo" if "PartB-demo" in self.db.collections else self.db.collection_ids[-1])
                first = (self.db.in_collection(self.collection) or self.db.scenarios)[0]
            if self.ui:
                self.ui.fill_scenarios(self.collection)
            self.select_scenario(first.id)
            if args.method:
                self.select_methods(args.method)
            if args.tick is not None:
                self.scrub_to(args.tick)
            self._bind_keys()
            self.accept("window-event", self._on_window)
            self._pan = None
            if not args.offscreen:
                self.taskMgr.add(self._update_task, "update")

        # -------------------------------------------------------------- helpers
        def _font(self, name):
            p = ASSETS / "fonts" / name
            if not p.exists():
                return None
            f = self.loader.loadFont(str(p))
            f.setPixelsPerUnit(72)
            return f

        def _ui_margins(self):
            a = self.iso.aspect()
            self.iso.set_margins(left=LEFT_W / (2 * a), right=RIGHT_W / (2 * a), top=TOP_H / 2, bottom=BOTTOM_H / 2)

        def _on_window(self, win):
            if win is self.win:
                self.iso.apply()
                if self.ui and not self.story:
                    self._ui_margins()

        def _bind_keys(self):
            self.accept("space", self.toggle_play)
            self.accept("r", self.restart_replay)
            self.accept("arrow_left", self.step_tick, [-1])
            self.accept("arrow_right", self.step_tick, [1])
            self.accept("arrow_left-repeat", self.step_tick, [-1])
            self.accept("arrow_right-repeat", self.step_tick, [1])
            self.accept("t", self.toggle_trails)
            self.accept("[", self.change_speed, [-1])
            self.accept("]", self.change_speed, [1])
            for i, m in enumerate(self.db.methods):
                self.accept(str(i + 1), self.select_methods, [m])
            self.accept("5", self.select_methods, ["All"])
            self.accept("a", self.select_methods, ["All"])
            self.accept("q", self.rotate_view, [-1])
            self.accept("e", self.rotate_view, [1])
            self.accept("wheel_up", self.zoom, [0.9])
            self.accept("wheel_down", self.zoom, [1.1])
            self.accept("mouse3", self._pan_start)
            self.accept("mouse3-up", self._pan_end)
            self.accept("s", self.start_story)
            self.accept("escape", self.stop_story)
            self.accept("f11", self.toggle_fullscreen)
            self.accept("h", lambda: self.ui and self.ui.toggle_help())
            self.accept("m", lambda: self.ui and self.ui.toggle_metrics())
            self.accept("v", self.toggle_evidence)

        # -------------------------------------------------------------- replay control
        def select_collection(self, cid):
            if self.story or cid not in self.db.collections:
                return
            self.collection = cid
            if self.ui:
                self.ui.fill_scenarios(cid)
            scs = self.db.in_collection(cid)
            if scs:
                self.select_scenario(scs[0].id)

        def toggle_evidence(self):
            if self.story:
                return
            if self.results is None:
                print("data/results_v12.json not found - run export_replays.py")
                return
            if self.evidence is None:
                from .evidence import EvidencePanel
                self.evidence = EvidencePanel(self, self.results)
            self.evidence.toggle()

        def select_scenario(self, sid):
            if self.story:
                return
            self.sc = self.db.by_id[sid]
            self.scene.load(self.sc)
            self.scene.set_quadrant(self.iso.quadrant())
            self.t = 0.0
            self.playing = False
            self._frame_building()
            if self.ui:
                self.ui.set_scenario(self.sc, self.end_tick())
                self.ui.set_methods(self.methods, self.all_mode)
            self.render_state(force=True)

        def _frame_building(self):
            self.iso.set_view(target=(10, 10, 0), film_h=21.5, az=45 - 90 * self.iso.quadrant(), el=ISO_EL)

        def select_methods(self, m):
            if self.story:
                return
            if m == "All":
                self.methods, self.all_mode = list(self.db.methods), True
            else:
                self.methods, self.all_mode = [m], False
            end = self.end_tick()
            self.t = min(self.t, end)
            if self.ui:
                self.ui.set_methods(self.methods, self.all_mode)
                self.ui.set_end(end)
            self.render_state(force=True)

        def end_tick(self):
            return self.sc.end_tick(self.methods)

        def toggle_play(self):
            if self.story:
                self.story.toggle_pause()
                return
            if not self.playing and self.t >= self.end_tick():
                self.t = 0.0
            self.playing = not self.playing

        def restart_replay(self):
            if self.story:
                self.story.restart()
                return
            self.t = 0.0
            self.playing = False
            self.render_state(force=True)

        def step_tick(self, d):
            if self.story:
                return
            self.playing = False
            self.t = max(0, min(self.end_tick(), math.floor(self.t + 1e-9) + d if d > 0 else math.ceil(self.t - 1e-9) + d))
            self.render_state()

        def scrub_to(self, tick):
            if self.story:
                return
            self.playing = False
            self.t = float(max(0, min(self.end_tick(), tick)))
            self.render_state()

        def set_speed(self, s):
            self.speed = s

        def change_speed(self, d):
            from .ui import SPEEDS
            i = min(range(len(SPEEDS)), key=lambda k: abs(SPEEDS[k] - self.speed))
            self.speed = SPEEDS[max(0, min(len(SPEEDS) - 1, i + d))]

        def toggle_trails(self):
            self.trails_on = not self.trails_on
            self.render_state()

        def rotate_view(self, d):
            if self.story:
                return
            q = (self.iso.quadrant() + d) % 4
            self.iso.set_view(az=45 - 90 * q)
            self.scene.set_quadrant(q)

        def zoom(self, f):
            if self.story:
                return
            self.iso.set_view(film_h=max(5.0, min(40.0, self.iso.film_h * f)))

        def _pan_start(self):
            if self.mouseWatcherNode.hasMouse() and not self.story:
                m = self.mouseWatcherNode.getMouse()
                self._pan = (m.x, m.y, self.iso.target)

        def _pan_end(self):
            self._pan = None

        def _do_pan(self):
            if not self._pan or not self.mouseWatcherNode.hasMouse():
                return
            m = self.mouseWatcherNode.getMouse()
            x0, y0, tgt = self._pan
            dx, dy = (m.x - x0), (m.y - y0)
            fh = self.iso.lens.getFilmSize()[1]
            fw = self.iso.lens.getFilmSize()[0]
            right = self.camera.getQuat(self.render).getRight()
            up = self.camera.getQuat(self.render).getUp()
            # move along ground: right vector and screen-up projected on the ground plane
            gu = (up.x, up.y)
            n = math.hypot(*gu) or 1
            k = 1 / math.sin(math.radians(self.iso.el))
            from panda3d.core import Point3
            self.iso.set_view(target=Point3(tgt.x - right.x * dx * fw / 2 - gu[0] / n * dy * fh / 2 * k,
                                            tgt.y - right.y * dx * fw / 2 - gu[1] / n * dy * fh / 2 * k, 0))

        def toggle_fullscreen(self):
            wp = WindowProperties()
            wp.setFullscreen(not self.win.getProperties().getFullscreen())
            self.win.requestProperties(wp)

        # -------------------------------------------------------------- frame update
        def render_state(self, force=False):
            end = self.end_tick()
            t = min(self.t, end)
            self.scene.update_hazards(min(int(math.floor(t)), end), self.anim_time, force=force)
            self.scene.update_agents(t, self.methods, self.trails_on, self.anim_time)
            if self.ui:
                self.ui.refresh(t, end, self.playing, self.speed, self.trails_on)

        def _update_task(self, task):
            dt = min(0.1, globalClock.getDt())
            self.anim_time += dt
            if self.story:
                self.story.advance(dt)
                return task.cont
            self._do_pan()
            if self.playing:
                self.t += dt * self.speed * BASE_TPS
                if self.t >= self.end_tick():
                    self.t = float(self.end_tick())
                    self.playing = False
            self.render_state()
            return task.cont

        # -------------------------------------------------------------- story
        def start_story(self):
            if self.story:
                return
            from .record import RecordError, load_record
            from .story import StoryDirector
            try:
                rec = load_record(args.record, self.db.doc)
            except (RecordError, FileNotFoundError) as e:
                msg = ("Story Mode needs a verified data/story_record.json.\n"
                       "Missing or invalid: " + str(e).splitlines()[0] + "\n"
                       "Add Successful_evacuation_demo_PartB.html with export_replays.py --demo-html, then run tools/make_story_record.py.")
                print(msg)
                self._flash_message(msg)
                if args.story_only:
                    raise SystemExit(2)
                return
            if self.evidence:
                self.evidence.hide()
            self.playing = False
            if self.ui:
                self.ui.hide()
            self.iso.set_margins(0, 0, 0, 0)
            self.story = StoryDirector(self, rec, self.results, start_delay=args.story_delay, timing=getattr(self, "story_timing", None))
            self.story.start()

        def _flash_message(self, msg):
            from direct.gui.OnscreenText import OnscreenText
            if getattr(self, "_msg", None):
                self._msg.destroy()
            self._msg = OnscreenText(text=msg, pos=(0, 0.1), scale=0.04, fg=(1, 1, 1, 1), bg=(0.5, 0.1, 0.1, 0.92),
                                     font=self.font, mayChange=True)
            self.taskMgr.doMethodLater(6.0, lambda t: self._msg.destroy(), "msg")

        def stop_story(self):
            if not self.story:
                if args.story_only:
                    sys.exit(0)
                return
            self.story.destroy()
            self.story = None
            if args.story_only:
                sys.exit(0)
            if self.ui:
                self.ui.show()
                self._ui_margins()
            self.scene.set_lighting()
            self.setBackgroundColor(0.42, 0.55, 0.66, 1)
            self.scene.exterior.hide()
            self.scene.fire_light_np.setPos(0, 0, -50)
            if self.ui:
                self.ui.fill_scenarios(self.collection)
            self.select_scenario(self.sc.id)

    return EvacApp()
