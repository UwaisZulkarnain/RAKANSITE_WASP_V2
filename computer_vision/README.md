# Computer Vision: PPE detector (YOLO26)

Detects people and the PPE they wear from a camera frame. Trained for the AROSHE 2026 showcase.

## Classes

| id | name | notes |
|---|---|---|
| 0 | person | |
| 1 | helmet | |
| 2 | vest | |
| 3 | goggles | shown as "Spec" in the app |
| 4 | gloves | **was boots in the old `cv_final.pt`**; boots are no longer detected |

Ids 0-3 are the same as the old `cv_final.pt`, so only code that uses class 4 has to change.

## Which model to use

| | yolo26s (main) | yolo26n (backup) |
|---|---|---|
| Folder | `wasp_ppe5_yolo26s/` | `wasp_ppe5_yolo26n/` |
| Test mAP50 | 0.856 | 0.829 |
| Test mAP50-95 | 0.656 | 0.612 |
| person / helmet / vest | 0.76 / 0.71 / 0.77 | 0.74 / 0.65 / 0.74 |
| goggles / gloves | 0.54 / 0.51 | 0.48 / 0.45 |
| Speed on the demo laptop (CPU, OpenVINO) | about 7 FPS | about 21 FPS |

Use **yolo26s**. If the laptop lags with the whole system running, switch to **yolo26n**: same classes, only the path changes.

Each model folder has the same model in three formats. Load the **OpenVINO folder** on the laptop, it is the fastest on CPU:

| File | Use |
|---|---|
| `ppe5_yolo26s_openvino_model/` | laptop / CPU (fastest) |
| `ppe5_yolo26s.pt` | PyTorch, or GPU |
| `ppe5_yolo26s.onnx` | other runtimes |
| `test_metrics.json`, `results.csv`, `*.png` | test scores and training curves |

## Try it on the webcam

From the repo root:

```
pip install -r computer_vision/requirements.txt
python computer_vision/test_cv.py
```

A window opens with boxes, FPS and a count per class. Press **Q** to quit.
Settings are at the top of `test_cv.py`: `MODEL_PATH`, `CAMERA` (0 = laptop webcam), `CONF` (0.35).

## Use it in the backend

```python
from ultralytics import YOLO

model = YOLO("computer_vision/wasp_ppe5_yolo26s/ppe5_yolo26s_openvino_model", task="detect")

result = model(frame, conf=0.35, imgsz=640, verbose=False)[0]   # frame = BGR image from OpenCV
for box in result.boxes:
    name = model.names[int(box.cls)]          # "person", "helmet", "vest", "goggles", "gloves"
    conf = float(box.conf)
    x1, y1, x2, y2 = box.xyxy[0].tolist()     # pixel corners
```

- Keep `imgsz=640`: the models were trained at 640.
- `conf=0.35` works well for gloves and goggles. Raise it (0.5) if you see wrong boxes, lower it (0.25) if PPE is missed.
- The model finds PPE items and people separately. To decide who is missing PPE, match each item to a person box,
  for example: helmet centre inside the top third of the person box, gloves near the person's hands (sides, middle height).
- Load the model once at start-up, not for every frame.

## Data and training

- **Data**: 9,099 images: Ultralytics Construction-PPE (Nov 2026, 1,000 construction-site photos) + SH17 (8,099 factory photos).
  Split train 7,279 / val 936 / test 884. Test scores above are on the 884 test images, which were never used in training.
- **Training**: Google Colab T4 GPU, 100 epochs, image size 640, augmentation tuned for a booth webcam (zoom, small tilts, lighting).
- **Known weak spots**: goggles and gloves are the hardest (small objects). On construction-site style photos the models score
  lower (yolo26s 0.23 mAP50-95 on the June Construction-PPE test set), and goggles are often missed there.
  A fine-tune of yolo26s with 1,416 extra construction photos is planned to improve this.

## Files

| File | What it does |
|---|---|
| `test_cv.py` | webcam test with FPS and counts |
| `compare_models.py` | compares models on the laptop: speed and what each detects (`python compare_models.py model_a model_b --source photo_folder`) |
| `train_yolo26_ppe5.ipynb` | training notebook for Google Colab |
| `build_ppe5_dataset.py` | merges the datasets into the 5 classes (the notebook runs it) |
| `wasp_ppe5_yolo26s/`, `wasp_ppe5_yolo26n/` | trained models and their results |

## Retrain or fine-tune

1. Google Drive: everything lives in one folder, `My Drive/WASP_PPE_training`:
   `runs/` (all runs, resumable), `june_construction_ppe.zip` (extra photos), `dataset_*.zip` (saved datasets).
   To train on another Google account, share that folder with it (Editor) and add a shortcut to it in that account's My Drive.
2. Open `train_yolo26_ppe5.ipynb` in Colab, Runtime > Change runtime type > **T4 GPU**.
3. Add a Colab Secret `KAGGLE_API_TOKEN` (kaggle.com > Settings > API), needed to download SH17.
4. Set the options in the first code cell (`MODEL`, `USE_JUNE`, `START_FROM`, `EPOCHS`), then **Run all**.
   If Colab disconnects, Run all again: it resumes from the last epoch.
5. The last cells print the test scores and download a zip with the exported model. Put its folder here, next to the others.

## Licences

SH17: CC BY-NC-SA 4.0 (non-commercial, credit the authors). Construction-PPE: AGPL-3.0 (Ultralytics). YOLO26: AGPL-3.0 (Ultralytics).
