import importlib
import sys


PACKAGES = [
    "flask", "flask_cors", "ultralytics", "cv2", "serial", "requests",
    "dotenv", "pygame", "numpy", "reportlab", "groq", "pytest", "torch",
    "torchvision", "gtts",
]


def main():
    import torch

    print("torch_cuda_available={}".format(torch.cuda.is_available()))
    if torch.cuda.is_available():
        print("torch_cuda_device={}".format(torch.cuda.get_device_name(0)))
    else:
        print("torch_cuda_device=NONE")

    failed = []
    for package in PACKAGES:
        try:
            importlib.import_module(package)
            print("import {}=PASS".format(package))
        except Exception as exc:
            failed.append(package)
            print("import {}=FAIL {}".format(package, type(exc).__name__))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
