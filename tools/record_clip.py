import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent


def open_camera():
    for index in (0, 1, 2):
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if cap.isOpened():
            ok, frame = cap.read()
            if ok:
                return cap, frame
        cap.release()
    return None, None


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: record_clip.py NAME [SECONDS=8]")
    name = sys.argv[1]
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    cap, first = open_camera()
    if cap is None:
        raise SystemExit("NO CAMERA")
    output_dir = ROOT / "data" / "eval" / "clips"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / (name + ".mp4")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (width, height))
    try:
        cv2.namedWindow("WASP clip recorder", cv2.WINDOW_NORMAL)
        for value in (3, 2, 1):
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                ok, frame = cap.read()
                if not ok:
                    continue
                preview = frame.copy()
                cv2.putText(preview, str(value), (width // 2 - 30, height // 2),
                            cv2.FONT_HERSHEY_SIMPLEX, 3.0, (40, 40, 214), 5, cv2.LINE_AA)
                cv2.imshow("WASP clip recorder", preview)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    return
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            ok, frame = cap.read()
            if not ok:
                break
            writer.write(frame)
            cv2.imshow("WASP clip recorder", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
        print(str(output))
    finally:
        writer.release()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
