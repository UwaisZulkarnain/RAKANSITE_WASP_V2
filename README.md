# WASP v2

WASP is a cheap, portable virtual OSH officer for construction sites. I use an XIAO ESP32-S3 sensor node, a webcam, a rules engine, voice warnings and a Site HMI dashboard to give fast, visible safety checks.

## How it works

The XIAO reads DHT11 temperature/humidity, MQ-2 gas and PIR motion every 2 seconds. AUTO: LAN first, USB serial backup; cloud only when the Cloud copy box is ticked. Explicit CLOUD mode also sends to Supabase. Source manager first-copy-wins logic removes duplicate samples and closes failover gaps. The laptop runs YOLO PPE detection on CUDA. One rulebook handles heat index, gas limits, primary/secondary PPE, tiers 1-4, deadband and clear delay. It drives voice warnings, alerts and the dashboard. A 2 Hz decision loop runs independently of camera frames.

Mode control supports AUTO, LAN, CLOUD and SERIAL, plus cloud copy.

## Hardware

- XIAO ESP32-S3 Sense
- DHT11: D1/GPIO2
- MQ-2 AO: D0/GPIO1
- PIR: D8/GPIO7
- Status LED: D10/GPIO9 through a resistor
- Solid: LAN live
- Slow: cloud only
- Fast: no live link

## Quick start

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu130
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
Copy-Item firmware\xiao_sensor_node\src\secrets.example.h firmware\xiao_sensor_node\src\secrets.h
C:\Users\uwais\.platformio\penv\Scripts\platformio.exe run -d firmware\xiao_sensor_node --target upload
.\.venv\Scripts\python.exe backend\main.py
```

Open http://localhost:5000.

## Folder map

- `backend/`: modular Python backend and Flask dashboard
- `firmware/xiao_sensor_node/`: XIAO sensor and communication firmware
- `computer_vision/`: Bon's YOLO26 work; I do not modify it
- `models/cv_final.pt`: current default YOLOv8n model
- `assets/tts/`: prerecorded warning audio
- `data/`: runtime databases, logs and reports
- `tests/`: backend tests
- `tools/`: verification and setup tools
- `reference/v1_ai/`: read-only v1 ML/LLM reference
- `docs/`: architecture, changelog and commands

## Models

The default is Bon's YOLO26s PPE model at `computer_vision/wasp_ppe5_yolo26s/ppe5_yolo26s.pt`, running at 640 px. It detects person, helmet, vest, goggles and gloves. Boots are no longer detected.

For the faster fallback, set `WASP_MODEL=computer_vision/wasp_ppe5_yolo26n/ppe5_yolo26n.pt`. To use the old v1 YOLOv8n model, set `WASP_MODEL=models/cv_final.pt` and `WASP_CV_IMGSZ=416`.

## Edge ML

The XIAO runs its own models: an anomaly detector that flags readings that don't look like a normal site (even below the alarm lines) and 5 minute forecasts for heat index and gas. The Decision panel shows both halves of the brain side by side: RULES (what WASP decides) and EDGE AI (what the XIAO predicts: anomaly meter, heat and gas now vs in 5 min, and how many minutes the AI warned before the rules). The header shows the EDGE AI status, the trend charts and the Showcase heat gauge show the 5 minute forecast. The rules still make every decision, so if the ML ever gets it wrong, the alarms don't change. SITE REPLAY (`R`) plays a simulated 4 hour site day through the real on-board models for demos. Training, data and results are in `ml/README.md`.

## CV checking

The CV layer uses Bon's YOLO26s PPE model plus a small pose model for body points, tracking and state smoothing. It reports close-up, waist-up and full-body framing and overlay guidance: `PPE MISSING`, `STEP BACK`, `MOVE CLOSER`, or `ALL PPE CLEAR`.

Record private clips with `tools\record_clip.py NAME [SECONDS]`. Add expected observations to `data\eval\expected.json`, then evaluate them with `tools\eval_clips.py`.

## Dashboard

I can resize and move every panel in the HMI with **EDIT LAYOUT** or `E`. Monitor and Camera Focus presets are available, and the browser remembers the layout; **RESET** restores the default. Double-click a panel header or use its maximize button, press `F` for camera fullscreen, and `T` for the theme. Camera controls let me toggle MARKERS, LABELS, ITEMS and POINTS; `?layout=camera` selects the camera preset, `?cam=mjpeg` forces fallback video, and `?cam=off` pauses it. `/classic` keeps the original dashboard.

Two more layouts sit in the LAYOUT dropdown (or `L`). **Rails** puts People and Events on glass rails inside the camera panel, with a SITE TODAY strip below. **Showcase** is the big-screen view: risk ribbon, safe-time board, last-hour risk timeline, PPE compliance and a heat index gauge. `C` cycles the environment colours (auto, grey, soft, full). Each MEDIUM/HIGH/CRITICAL alert keeps a small snapshot in `data\snapshots` for 7 days, shown on its event card. The engine repeats RISK_HIGH every 30 s while an alarm stays on, so the event list merges those repeats into one entry with a count, and SITE TODAY counts alarms, not reminders.

## Team

- Uwais: backend, integration and v2 rebuild
- Paen: IoT and v1
- Bon: computer vision

## Licence

MIT. Third-party datasets and models keep their own licences; see `computer_vision/README.md`.
