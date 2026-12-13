import logging
import subprocess
import threading
import time
from datetime import datetime

import cv2
import numpy as np
import torch
from ultralytics import YOLO

from wasp.vision.ppe import assess_person, get_effective_segment

log = logging.getLogger("wasp.cv")

STATUS_FONT = cv2.FONT_HERSHEY_SIMPLEX
WHITE = (230, 230, 230)
YELLOW = (0, 196, 245)
RED = (40, 40, 214)
GREEN = (120, 200, 120)


def draw_status_bar(frame, items):
    h, w = frame.shape[:2]
    scale = max(0.45, w / 1400)
    thick = 1
    bar_h = int(30 * scale / 0.45)
    roi = frame[h - bar_h:h]
    cv2.addWeighted(np.full_like(roi, 18), 0.78, roi, 0.22, 0, roi)
    x = 10
    baseline_y = h - int(bar_h * 0.32)
    for text, color in items:
        cv2.putText(frame, text, (x, baseline_y), STATUS_FONT, scale, color, thick, cv2.LINE_AA)
        (tw, _), _ = cv2.getTextSize(text, STATUS_FONT, scale, thick)
        x += tw + int(18 * scale / 0.45)
    return frame


def get_gpu_usage():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=0.5)
        if result.returncode != 0:
            return None
        return int(float(result.stdout.strip().splitlines()[0]))
    except Exception:
        return None


class Detector(threading.Thread):
    def __init__(self, cfg, store) -> None:
        super().__init__(daemon=True, name="cv")
        self.cfg = cfg
        self.store = store
        self.cuda = torch.cuda.is_available()
        self.model = YOLO(str(cfg.model_path))
        if self.cuda:
            self.model.to("cuda")
        self.supported = set(self.model.names.values()) - {"person"}
        self.store.set_cv({"classes": sorted(self.supported), "model": cfg.model_label})
        log.info("CV classes: %s", ", ".join(sorted(self.supported)))

    def _open_camera(self):
        if self.cfg.use_xiao_cam:
            cap = cv2.VideoCapture(self.cfg.xiao_stream_url)
            if cap.isOpened():
                return cap, "xiao"
            cap.release()
        for idx in self.cfg.camera_indices:
            candidate = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            candidate.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            candidate.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            if candidate.isOpened():
                return candidate, f"webcam:{idx}"
            candidate.release()
        return None, None

    def run(self) -> None:
        if self.cfg.simulate_cv:
            from wasp.vision.simulate import CvSimulator
            CvSimulator(self.store).start()
            return
        cap = None
        source = None
        frame_counter = 0
        fps_start = time.time()
        fps_counter = 0
        rolling_fps = 0.0
        last_retry = 0.0
        last_summary = time.time()
        while True:
            if cap is None:
                now = time.time()
                if now - last_retry >= 30.0:
                    last_retry = now
                    cap, source = self._open_camera()
                    if cap is None:
                        self.store.set_cv({"online": False, "source": None})
                    else:
                        self.store.set_cv({"online": True, "source": source})
                time.sleep(0.5)
                continue
            ret, frame = cap.read()
            if not ret:
                cap.release()
                cap = None
                self.store.set_cv({"online": False, "source": None})
                continue
            frame_counter += 1
            if not self.cuda and frame_counter % 2 != 0:
                continue
            try:
                results = self.model(frame, conf=self.cfg.cv_conf, imgsz=self.cfg.cv_imgsz, verbose=False)
                annotated = results[0].plot()
                persons, ppe_items = [], []
                for box in results[0].boxes:
                    cls = int(box.cls[0])
                    conf = float(box.conf[0])
                    name = results[0].names[cls].lower()
                    bbox = [round(v) for v in box.xyxy[0].tolist()]
                    if name == "person":
                        persons.append({"bbox": bbox, "confidence": round(conf, 2)})
                    else:
                        ppe_items.append({"class_name": name, "bbox": bbox})
                person_outputs = []
                for idx, person in enumerate(persons, start=1):
                    p_box = person["bbox"]
                    segment = get_effective_segment(p_box, frame.shape)
                    result = assess_person(p_box, ppe_items, segment, self.supported)
                    person_outputs.append({
                        "id": f"P{idx}", "bbox": p_box, "confidence": person["confidence"],
                        "segment": segment, "present": result["present"], "missing": result["missing"],
                        "vest_unverified": result["vest_unverified"], "status": result["status"],
                    })
                fps_counter += 1
                elapsed = time.time() - fps_start
                if elapsed >= 1.0:
                    rolling_fps = fps_counter / elapsed
                    fps_counter = 0
                    fps_start = time.time()
                gpu = get_gpu_usage()
                violations = sum(p["status"] == "VIOLATION" for p in person_outputs)
                draw_status_bar(annotated, [
                    (self.cfg.model_label.upper(), YELLOW),
                    ("CUDA" if self.cuda else "CPU", GREEN if self.cuda else WHITE),
                    (f"FPS {rolling_fps:.1f}", WHITE),
                    (f"GPU {gpu}%" if gpu is not None else "GPU --", WHITE),
                    (f"PERSONS {len(person_outputs)}", WHITE),
                    (f"VIOLATIONS {violations}", RED if violations else WHITE),
                    (f"CONF {self.cfg.cv_conf}", WHITE),
                    (f"{self.cfg.cv_imgsz}PX", WHITE),
                ])
                self.store.set_cv({
                    "online": True, "person_count": len(person_outputs), "persons": person_outputs,
                    "fps": round(rolling_fps, 1), "gpu": gpu, "classes": sorted(self.supported),
                    "last_update": datetime.now().strftime("%H:%M:%S"), "source": source,
                    "model": self.cfg.model_label,
                })
                self.store.set_frame(annotated)
                if time.time() - last_summary >= 5.0:
                    log.info(
                        "cv model=%s fps=%.1f persons=%d violations=%d",
                        self.cfg.model_label, rolling_fps,
                        len(person_outputs), violations,
                    )
                    last_summary = time.time()
            except Exception:
                log.exception("frame processing failed")
            time.sleep(0.01)
