import logging
import subprocess
import threading
import time
from datetime import datetime

import cv2
import torch
from ultralytics import YOLO

from wasp.vision.ppe import expand_box, get_body_zones, get_effective_segment, match_ppe_to_zone

log = logging.getLogger("wasp.cv")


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
        self.store.set_cv({"classes": sorted(self.supported)})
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
                results = self.model(frame, conf=self.cfg.cv_conf, verbose=False, imgsz=self.cfg.cv_imgsz)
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
                    zones = get_body_zones(expand_box(p_box, 30))
                    segment = get_effective_segment(p_box, frame.shape)
                    present = set()
                    for item in ppe_items:
                        name = item["class_name"]
                        box = item["bbox"]
                        zone = "head" if name in ("helmet", "goggles") else "torso" if name == "vest" else "foot"
                        if zone in zones and match_ppe_to_zone(box, zones[zone]):
                            present.add(name)
                    required = {
                        "head": ["helmet", "goggles", "vest"],
                        "torso": ["helmet", "goggles", "vest"],
                        "full": ["helmet", "goggles", "vest", "boots", "gloves"],
                    }[segment]
                    required = [item for item in required if item in self.supported]
                    missing = [item for item in required if item not in present]
                    vest_unverified = segment == "head" and "vest" in self.supported
                    status = "VIOLATION" if any(item in missing for item in ("helmet", "vest")) else "WARN" if missing or vest_unverified else "SAFE"
                    person_outputs.append({
                        "id": f"P{idx}", "bbox": p_box, "confidence": person["confidence"],
                        "segment": segment, "present": sorted(present), "missing": missing,
                        "vest_unverified": vest_unverified, "status": status,
                    })
                fps_counter += 1
                elapsed = time.time() - fps_start
                if elapsed >= 1.0:
                    rolling_fps = fps_counter / elapsed
                    fps_counter = 0
                    fps_start = time.time()
                gpu = get_gpu_usage()
                lines = [
                    ("CUDA" if self.cuda else "CPU", (0, 255, 0) if self.cuda else (0, 255, 255)),
                    (f"GPU: {gpu}%" if gpu is not None else "GPU: --%", (0, 255, 0) if gpu is not None else (160, 160, 160)),
                    (f"FPS: {rolling_fps:.1f}", (255, 255, 255)),
                    (f"Persons: {len(person_outputs)}", (255, 255, 255)),
                    (f"Violations: {sum(p['status'] == 'VIOLATION' for p in person_outputs)}", (255, 150, 150)),
                    (f"Conf: {self.cfg.cv_conf}", (200, 200, 255)),
                    ("Decision: rules", (255, 255, 255)),
                ]
                font = cv2.FONT_HERSHEY_SIMPLEX
                for i, (text, color) in enumerate(lines):
                    cv2.putText(annotated, text, (10, 30 + i * 22), font, 0.55, color, 1, cv2.LINE_AA)
                violations = sum(p["status"] == "VIOLATION" for p in person_outputs)
                self.store.set_cv({
                    "online": True, "person_count": len(person_outputs), "persons": person_outputs,
                    "fps": round(rolling_fps, 1), "gpu": gpu, "classes": sorted(self.supported),
                    "last_update": datetime.now().strftime("%H:%M:%S"), "source": source,
                })
                self.store.set_frame(annotated)
                if time.time() - last_summary >= 5.0:
                    log.info("fps=%.1f persons=%d violations=%d", rolling_fps, len(person_outputs), violations)
                    last_summary = time.time()
            except Exception:
                log.exception("frame processing failed")
            time.sleep(0.01)
