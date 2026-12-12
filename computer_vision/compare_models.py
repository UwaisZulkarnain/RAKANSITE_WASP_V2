"""
Compare PPE models on THIS laptop (CPU): speed per frame and what each one detects.

    python compare_models.py ppe5_yolo26n.pt ppe5_yolo26s.pt
    python compare_models.py ppe5_yolo26s.pt ppe5_yolo26s_openvino_model --source photo_folder

--source: webcam index (default 0) or a folder of images.
Prints average ms/frame, FPS and how often each class was seen, and the test mAP
from test_metrics.json if it sits next to the model.
"""

import argparse
import json
import time
from collections import Counter
from pathlib import Path

import cv2
from ultralytics import YOLO


def frames(source, n):
    if source.isdigit():
        cap = cv2.VideoCapture(int(source))
        try:
            for _ in range(n):
                ok, frame = cap.read()
                if not ok:
                    raise SystemExit(f"Camera {source} gave no frame")
                yield frame
        finally:
            cap.release()
    else:
        imgs = sorted(p for p in Path(source).iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
        if not imgs:
            raise SystemExit(f"No images in {source}")
        for i in range(n):
            yield cv2.imread(str(imgs[i % len(imgs)]))


def run(model_path, source, n, imgsz, conf):
    model = YOLO(model_path, task="detect")
    seen = Counter()
    times = []
    for i, frame in enumerate(frames(source, n + 5)):
        t = time.perf_counter()
        r = model.predict(frame, imgsz=imgsz, conf=conf, device="cpu", verbose=False)[0]
        if i >= 5:  # first frames are warm-up
            times.append(time.perf_counter() - t)
            seen.update({r.names[int(c)] for c in r.boxes.cls})
    ms = 1000 * sum(times) / len(times)
    metrics = Path(model_path).with_name("test_metrics.json")
    return {
        "model": model_path,
        "ms_per_frame": round(ms, 1),
        "fps": round(1000 / ms, 1),
        "frames_with_class": dict(seen),
        "test_mAP50-95": json.loads(metrics.read_text()).get("mAP50-95") if metrics.exists() else None,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("models", nargs="+")
    ap.add_argument("--source", default="0")
    ap.add_argument("--frames", type=int, default=100)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, default=0.35)
    a = ap.parse_args()
    for m in a.models:
        print(json.dumps(run(m, a.source, a.frames, a.imgsz, a.conf), indent=2))
