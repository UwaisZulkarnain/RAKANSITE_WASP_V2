import io
import logging
import sys
from pathlib import Path

import numpy as np
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from wasp.config import load_config


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def main():
    cfg = load_config()
    model = YOLO(str(cfg.model_path))
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    capture = Capture()
    log = logging.getLogger("ultralytics")
    log.addHandler(capture)
    try:
        result = model.predict(
            frame,
            imgsz=cfg.cv_imgsz,
            quantize=16,
            device=0 if __import__("torch").cuda.is_available() else "cpu",
            verbose=False,
        )[0]
    finally:
        log.removeHandler(capture)
    deprecated = [r for r in capture.records if "deprecated" in r.getMessage().lower()]
    if not deprecated and result is not None:
        print("quantize=16 OK")
        return 0
    print("quantize=16 FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
