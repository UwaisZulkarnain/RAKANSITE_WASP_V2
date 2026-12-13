import time
from collections import Counter
from pathlib import Path

import cv2
from ultralytics import YOLO


ROOT = Path(__file__).resolve().parent.parent
MODEL_PATH = ROOT / "models" / "cv_final.pt"
OUTPUT_DIR = ROOT / "data" / "logs" / "cv_samples"


def open_camera():
    for index in (0, 1, 2):
        camera = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if camera.isOpened():
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            ok, frame = camera.read()
            if ok and frame is not None:
                print(f"Camera index {index} opened: {frame.shape[1]}x{frame.shape[0]}")
                return camera, index
        camera.release()
    return None, None


def main():
    if not MODEL_PATH.exists():
        print(f"Model missing: {MODEL_PATH}")
        return 1

    camera, index = open_camera()
    if camera is None:
        print("No webcam opened on indices 0, 1, or 2")
        return 1

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    model = YOLO(str(MODEL_PATH))
    print(f"Model: {MODEL_PATH}")
    print(f"Classes: {model.names}")
    print("Device: cpu" if not __import__("torch").cuda.is_available() else "gpu")

    start = time.monotonic()
    second = 0
    frame_count = 0
    inference_ms = []
    detections = Counter()
    saved = 0

    try:
        while time.monotonic() - start < 30:
            elapsed = time.monotonic() - start
            ok, frame = camera.read()
            if not ok:
                continue
            frame_count += 1

            inference_start = time.perf_counter()
            results = model(frame, conf=0.35, verbose=False, imgsz=416)
            inference_ms.append((time.perf_counter() - inference_start) * 1000.0)

            annotated = results[0].plot()
            for box in results[0].boxes:
                cls = int(box.cls[0])
                detections[results[0].names[cls]] += 1

            if int(elapsed) > second:
                second = int(elapsed)
                window_ms = inference_ms[-max(frame_count, 1):]
                fps = frame_count / elapsed
                mean_ms = sum(inference_ms[-30:]) / len(inference_ms[-30:])
                counts = dict(Counter(detections))
                print(f"{second}s FPS={fps:.2f} mean_inference_ms={mean_ms:.2f} detections={counts}")

            if elapsed >= 10 * (saved + 1) and saved < 3:
                output = OUTPUT_DIR / f"cv_sample_{saved + 1}.jpg"
                cv2.imwrite(str(output), annotated)
                print(f"Saved {output}")
                saved += 1
    finally:
        camera.release()
        cv2.destroyAllWindows()

    elapsed = time.monotonic() - start
    mean_inference_ms = sum(inference_ms) / len(inference_ms) if inference_ms else 0
    print(f"Summary FPS={frame_count / elapsed:.2f} mean_inference_ms={mean_inference_ms:.2f}")
    print(f"Class counts={dict(detections)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
