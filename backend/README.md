# WASP backend

I built this as a modular Python service.

## Modules

- `wasp/comm/`: LAN, serial and cloud inputs plus mode control
- `wasp/state.py`: shared sensor, CV and decision state
- `wasp/decision/`: rule evaluation and 2 Hz engine
- `wasp/vision/`: webcam and YOLO PPE detection
- `wasp/storage/db.py`: SQLite state
- `wasp/reports/`: daily and PDF reports
- `wasp/web/`: Flask API and dashboard

## Run

```powershell
.\.venv\Scripts\python.exe backend\main.py
```

Open `http://localhost:5000`.

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe tools\comm_selftest.py
```

## Environment

Use `.env.example` as the template. Important options include `WASP_PORT`, `WASP_SERIAL_PORT`, `WASP_CLOUD`, `WASP_TTS`, `WASP_MODEL`, `WASP_HEAT_WINDOW_S`, `WASP_GAS_MEDIUM`, `WASP_GAS_HIGH`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `WASP_INGEST_TOKEN` and `GROQ_API_KEY`.

## Decision rules

| Source | LOW | MEDIUM | HIGH | CRITICAL |
|---|---|---|---|---|
| Heat | Normal | Moderate | High | Very high |
| Gas | Below medium | Medium | High | Heat and high gas |
| PPE | Required items present | Lower-risk issue or vest unverified | Helmet/harness issue | Helmet/harness issue plus critical heat/gas |
| Stale sensor | Environment LOW | Environment LOW | Environment LOW | Environment LOW |
