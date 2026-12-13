import logging
import threading
import time
from datetime import datetime
from time import perf_counter

import torch

from wasp.vision.draw import draw_banner, draw_people, draw_status_bar, GREEN, RED, WHITE, YELLOW
from wasp.vision.grabber import FrameGrabber
from wasp.vision.gpu import GpuMonitor
from wasp.vision.pipeline import PpePipeline
from wasp.vision.overlay import build_overlay


log = logging.getLogger("wasp.cv")


class Detector(threading.Thread):
    def __init__(self, cfg, store) -> None:
        super().__init__(daemon=True, name="cv")
        self.cfg = cfg
        self.store = store
        self.pipeline = PpePipeline(cfg)
        self.grabber = FrameGrabber(cfg)
        self.gpu = GpuMonitor()
        self.store.set_cv({
            "classes": sorted(self.pipeline.supported),
            "model": cfg.model_label,
            "pose": self.pipeline.pose is not None,
        })

    def run(self) -> None:
        if self.cfg.simulate_cv:
            from wasp.vision.simulate import CvSimulator
            CvSimulator(self.store).start()
            return
        self.grabber.start()
        self.gpu.start()
        last_fid = 0
        fps_start = time.monotonic()
        fps_count = 0
        rolling_fps = 0.0
        last_summary = time.monotonic()
        while True:
            frame, fid, ts = self.grabber.latest()
            if frame is None:
                self.store.set_cv({"online": False, "source": None})
                self.store.set_live(None, None, last_fid)
                time.sleep(0.5)
                continue
            if fid == last_fid:
                time.sleep(0.002)
                continue
            last_fid = fid
            loop_t0 = perf_counter()
            res = self.pipeline.run(frame, time.monotonic())
            self.store.set_live(
                frame,
                build_overlay(
                    res.persons,
                    res.items,
                    res.guidance,
                    frame.shape,
                    fid,
                    fps=rolling_fps,
                    latency_ms=(time.monotonic() - ts) * 1000,
                    pose=res.pose_active,
                ),
                fid,
            )
            annotated = frame.copy()
            draw_people(annotated, res.persons, res.items)
            draw_banner(annotated, res.guidance)
            fps_count += 1
            elapsed = time.monotonic() - fps_start
            if elapsed >= 1.0:
                rolling_fps = fps_count / elapsed
                fps_count = 0
                fps_start = time.monotonic()
            draw_t0 = perf_counter()
            violations = sum(p["status"] == "VIOLATION" for p in res.persons)
            draw_status_bar(annotated, [
                (self.cfg.model_label.upper(), YELLOW),
                ("CUDA" if torch.cuda.is_available() else "CPU", GREEN if torch.cuda.is_available() else WHITE),
                ("POSE ON" if res.pose_active else "POSE OFF", GREEN if res.pose_active else WHITE),
                ("FPS {:.1f}".format(rolling_fps), WHITE),
                ("GPU {}%".format(self.gpu.value) if self.gpu.value is not None else "GPU --", WHITE),
                ("PERSONS {}".format(len(res.persons)), WHITE),
                ("VIOLATIONS {}".format(violations), RED if violations else WHITE),
                ("CONF CLS {:.2f}".format(self.cfg.cv_conf), WHITE),
                ("{}PX".format(self.cfg.cv_imgsz), WHITE),
            ])
            draw_ms = (perf_counter() - draw_t0) * 1000
            capture = self.grabber.info()
            timing = {
                **res.timing,
                "draw_ms": draw_ms,
                "loop_ms": (perf_counter() - loop_t0) * 1000,
                "frame_age_ms": (time.monotonic() - ts) * 1000,
            }
            self.store.set_cv({
                "online": True,
                "source": capture["source"],
                "person_count": len(res.persons),
                "persons": res.persons,
                "guidance": res.guidance,
                "fps": round(rolling_fps, 1),
                "gpu": self.gpu.value,
                "classes": sorted(self.pipeline.supported),
                "model": self.cfg.model_label,
                "pose": res.pose_active,
                "timing": timing,
                "capture": capture,
                "last_update": datetime.now().strftime("%H:%M:%S"),
            })
            self.store.set_frame(annotated, fid)
            if time.monotonic() - last_summary >= 5.0:
                log.info(
                    "cv model=%s pose=%s fps=%.1f ppe=%.1fms pose=%.1fms logic=%.1fms draw=%.1fms capture=%.1ffps(%s) persons=%d guidance=%s",
                    self.cfg.model_label, "on" if res.pose_active else "off", rolling_fps,
                    timing["ppe_ms"], timing["pose_ms"], timing["logic_ms"], draw_ms,
                    capture["fps_actual"], capture["fourcc"], len(res.persons), res.guidance["code"],
                )
                last_summary = time.monotonic()
