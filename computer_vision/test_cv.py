"""Born: Use this to test the PPE model on the laptop webcam, independent of the backend.

    python test_cv.py

Press Q to quit. Change the settings below to try another model or camera.
"""
import time
from collections import Counter
from pathlib import Path

import cv2
from ultralytics import YOLO

HERE = Path(__file__).parent

# ===== SETTINGS =====
MODEL_PATH = HERE / "wasp_ppe5_yolo26n" / "ppe5_yolo26n_openvino_model"  # or .../ppe5_yolo26n.pt (slower on CPU)
CAMERA = 0          # 0 = laptop webcam, 1 = USB camera
CONF = 0.35         # lower = catches more gloves/goggles but more false boxes; higher = stricter
IMGSZ = 640         # must match training size
CAM_W, CAM_H = 1280, 720  # ask the webcam for HD; it falls back to what it supports


def annotate(model, frame, fps):
    """Run the model on one frame and draw boxes, FPS and per-class counts."""
    result = model(frame, conf=CONF, imgsz=IMGSZ, verbose=False)[0]
    out = result.plot()
    counts = Counter(model.names[int(c)] for c in result.boxes.cls)

    lines = [f"FPS: {fps:.1f}"] + [f"{name}: {counts.get(name, 0)}" for name in model.names.values()]
    for i, text in enumerate(lines):
        y = 30 + i * 28
        cv2.putText(out, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4)
        cv2.putText(out, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
    return out, counts


def main():
    print("[TEST] Loading model...")
    model = YOLO(str(MODEL_PATH), task="detect")
    print(f"[TEST] Model loaded. Classes: {model.names}")

    cap = cv2.VideoCapture(CAMERA)
    if not cap.isOpened():
        print(f"[TEST] ERROR: Cannot open camera {CAMERA}")
        return
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)

    print("[TEST] Press 'Q' to quit")
    fps, last, last_print = 0.0, time.perf_counter(), 0.0
    while True:
        ret, frame = cap.read()
        if not ret:
            break

        annotated, counts = annotate(model, frame, fps)

        now = time.perf_counter()
        fps = 0.9 * fps + 0.1 / (now - last) if fps else 1 / (now - last)  # smoothed so the number does not jump
        last = now
        if now - last_print > 1:  # print once a second, not every frame (printing slows the loop)
            print(f"[DETECTED] {dict(counts)}  FPS {fps:.1f}")
            last_print = now

        cv2.imshow("WASP CV Test", annotated)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()
    print("[TEST] Done")


if __name__ == "__main__":
    main()
