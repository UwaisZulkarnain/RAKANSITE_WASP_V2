import time
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO


ROOT = Path(__file__).resolve().parent.parent
MODELS = [
    "computer_vision/wasp_ppe5_yolo26s/ppe5_yolo26s.pt",
    "computer_vision/wasp_ppe5_yolo26n/ppe5_yolo26n.pt",
    "models/cv_final.pt",
]


def grab_frame():
    camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    frame = None
    if camera.isOpened():
        ok, frame = camera.read()
        if not ok or frame is None:
            frame = None
    camera.release()
    if frame is None:
        frame = __import__("numpy").zeros((480, 640, 3), dtype="uint8")
    return frame


def main():
    frame = grab_frame()
    cuda = torch.cuda.is_available()
    for relative in MODELS:
        path = ROOT / relative
        if not path.exists():
            print("{} PASS=false evidence=model_missing".format(relative))
            continue
        model = YOLO(str(path))
        if cuda:
            model.to("cuda")
        names = sorted(set(model.names.values()) - {"person"})
        print("{} names={}".format(relative, names))
        for _ in range(5):
            model(frame, conf=0.35, imgsz=640, verbose=False)
        started = time.perf_counter()
        for _ in range(50):
            model(frame, conf=0.35, imgsz=640, verbose=False)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        avg_ms = elapsed_ms / 50.0
        fps = 1000.0 / avg_ms
        print("{} avg_ms={:.2f} fps={:.2f} cuda={}".format(relative, avg_ms, fps, cuda))


if __name__ == "__main__":
    main()
