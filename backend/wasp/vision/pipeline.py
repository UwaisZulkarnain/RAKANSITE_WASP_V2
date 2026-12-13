from dataclasses import dataclass
from time import perf_counter

import numpy as np
import torch
from ultralytics import YOLO

from wasp.vision.guidance import compute_guidance
from wasp.vision.pose import pose_framing, pose_zones, visible_points
from wasp.vision.ppe import box_zones, expand_box, get_effective_segment, item_states, summarize, center, inside
from wasp.vision.smoothing import ItemSmoother


@dataclass
class FrameResult:
    persons: list
    items: list
    guidance: dict
    timing: dict
    pose_active: bool


def assign_items(items, person_zones):
    assigned = [[] for _ in person_zones]
    for det in items:
        c = center(det["bbox"])
        best, best_d = None, None
        for idx, zones in enumerate(person_zones):
            for z in zones.get(det["class_name"], []):
                if inside(c, z):
                    zc = ((z[0] + z[2]) / 2, (z[1] + z[3]) / 2)
                    d = (c[0] - zc[0]) ** 2 + (c[1] - zc[1]) ** 2
                    if best_d is None or d < best_d:
                        best, best_d = idx, d
        if best is not None:
            assigned[best].append(det)
    return assigned


def filter_by_class_conf(dets, class_conf, default=0.35):
    return [d for d in dets if d["confidence"] >= class_conf.get(d["class_name"], default)]


class PpePipeline:
    def __init__(self, cfg):
        self.cfg = cfg
        self.device = 0 if torch.cuda.is_available() else "cpu"
        self.half = cfg.cv_half and self.device == 0
        self.ppe = YOLO(str(cfg.model_path))
        self.supported = set(self.ppe.names.values()) - {"person"}
        self.pose = YOLO(str(cfg.cv_pose_model)) if cfg.cv_use_pose and cfg.cv_pose_model.exists() else None
        if cfg.cv_use_pose and self.pose is None:
            import logging
            logging.getLogger("wasp.cv").warning("pose model missing, using box framing")
        self.class_conf = cfg.cv_class_conf
        self.min_conf = min(self.class_conf.values())
        self.smoother = ItemSmoother(cfg.cv_smooth_frames, cfg.cv_worn_ratio)
        self.precision_kwargs = {"quantize": 16} if self.half else {}
        zero = np.zeros((cfg.cam_height, cfg.cam_width, 3), dtype=np.uint8)
        self.ppe.predict(zero, conf=self.min_conf, imgsz=cfg.cv_imgsz, device=self.device, verbose=False,
                         **self.precision_kwargs)
        if self.pose is not None:
            self.pose.predict(zero, conf=self.class_conf.get("person", 0.45), imgsz=cfg.cv_imgsz,
                              device=self.device, verbose=False, **self.precision_kwargs)

    def run(self, frame, now):
        t0 = perf_counter()
        ppe_result = self.ppe.predict(
            frame, conf=self.min_conf, imgsz=self.cfg.cv_imgsz,
            device=self.device, verbose=False, **self.precision_kwargs,
        )[0]
        names = ppe_result.names
        dets = []
        for box in ppe_result.boxes:
            cls = int(box.cls[0])
            dets.append({
                "class_name": names[cls].lower(),
                "confidence": float(box.conf[0]),
                "bbox": [int(v) for v in box.xyxy[0].tolist()],
            })
        dets = filter_by_class_conf(dets, self.class_conf)
        items = [d for d in dets if d["class_name"] != "person"]
        ppe_persons = [d for d in dets if d["class_name"] == "person"]
        t1 = perf_counter()

        persons_raw = []
        if self.pose is not None:
            pose_result = self.pose.track(
                frame, persist=True, tracker="bytetrack.yaml",
                conf=self.class_conf.get("person", 0.45),
                imgsz=self.cfg.cv_imgsz, **self.precision_kwargs,
                device=self.device, verbose=False,
            )[0]
            boxes = pose_result.boxes
            ids = boxes.id
            keypoints = pose_result.keypoints
            h, w = frame.shape[:2]
            for i, box in enumerate(boxes):
                track_id = int(ids[i]) if ids is not None else None
                conf = float(box.conf[0])
                bbox = [int(v) for v in box.xyxy[0].tolist()]
                pts = {}
                if keypoints is not None and i < len(keypoints.xy):
                    kc = keypoints.conf[i] if keypoints.conf is not None else np.zeros(17)
                    pts = visible_points(keypoints.xy[i].cpu().numpy(), kc.cpu().numpy(), w, h, self.cfg.cv_kp_conf)
                persons_raw.append({"bbox": bbox, "confidence": conf, "track_id": track_id, "pts": pts})
        if not persons_raw:
            if not self.pose and self.cfg.cv_track:
                track_result = self.ppe.track(
                    frame, persist=True, tracker="bytetrack.yaml",
                    conf=self.min_conf, imgsz=self.cfg.cv_imgsz,
                    device=self.device, verbose=False, **self.precision_kwargs,
                )[0]
                ids = track_result.boxes.id
                for i, box in enumerate(track_result.boxes):
                    cls = int(box.cls[0])
                    name = track_result.names[cls].lower()
                    if name == "person":
                        persons_raw.append({
                            "bbox": [int(v) for v in box.xyxy[0].tolist()],
                            "confidence": float(box.conf[0]),
                            "track_id": int(ids[i]) if ids is not None else None,
                            "pts": {},
                        })
            else:
                persons_raw = [
                    {"bbox": p["bbox"], "confidence": p["confidence"], "track_id": None, "pts": {}}
                    for p in ppe_persons
                ]
        t2 = perf_counter()

        person_zones = []
        framings = []
        for person in persons_raw:
            pts = person["pts"]
            framing = pose_framing(pts) if pts else get_effective_segment(person["bbox"], frame.shape)
            zones = pose_zones(pts, person["bbox"]) if pts else box_zones(expand_box(person["bbox"], margin=30), framing)
            person_zones.append(zones)
            framings.append(framing)
        assigned = assign_items(items, person_zones)

        persons = []
        for i, person in enumerate(persons_raw):
            raw = item_states(person_zones[i], assigned[i], self.supported)
            too_far = person["bbox"][3] - person["bbox"][1] < self.cfg.cv_min_person_px
            if too_far:
                raw = {k: ("na" if v == "na" else "not_visible") for k, v in raw.items()}
            states = self.smoother.update(person["track_id"], raw, now)
            summary = summarize(states, too_far)
            persons.append({
                "id": "P{}".format(person["track_id"]) if person["track_id"] is not None else "P{}".format(i + 1),
                "track_id": person["track_id"],
                "bbox": person["bbox"],
                "confidence": round(person["confidence"], 2),
                "segment": framings[i],
                "framing": framings[i],
                "pose": bool(person["pts"]),
                "items": states,
                "present": summary["present"],
                "missing": summary["missing"],
                "vest_unverified": summary["vest_unverified"],
                "status": summary["status"],
                "too_far": too_far,
                "zones": person_zones[i],
                "kp": person["pts"],
            })
        t3 = perf_counter()
        self.smoother.prune(now)
        guidance = compute_guidance(persons, self.supported)
        return FrameResult(
            persons=persons,
            items=items,
            guidance=guidance,
            timing={
                "ppe_ms": (t1 - t0) * 1000,
                "pose_ms": (t2 - t1) * 1000,
                "logic_ms": (t3 - t2) * 1000,
            },
            pose_active=self.pose is not None,
        )
