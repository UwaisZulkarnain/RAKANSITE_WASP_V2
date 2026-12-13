from pathlib import Path

from ultralytics import YOLO


ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"


def main():
    MODELS.mkdir(parents=True, exist_ok=True)
    for name in ("yolo26n-pose.pt", "yolo11n-pose.pt"):
        try:
            model = YOLO(name)
            source = (ROOT / name).resolve()
            if not source.is_file():
                source = Path(model.ckpt_path).resolve()
            if not source.is_file():
                print("failed: {} not downloaded".format(name))
                continue
            destination = MODELS / name
            if source != destination:
                destination.write_bytes(source.read_bytes())
            stray = ROOT / name
            if stray.is_file() and stray != destination:
                stray.unlink()
            print("{} {}".format(name, destination.stat().st_size))
            return
        except Exception as exc:
            print("failed: {} {}".format(name, exc))
    raise SystemExit(1)


if __name__ == "__main__":
    main()
