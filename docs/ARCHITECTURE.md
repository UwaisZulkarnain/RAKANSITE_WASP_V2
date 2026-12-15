# WASP v2 architecture

## Data flow

XIAO sensor node -> LAN / serial / cloud -> source manager -> Store -> 2 Hz decision engine -> TTS, alerts, notifier and node ALERT. Detector -> Store. Flask `/api/state` -> Site HMI dashboard.

## Modules

| Module | Job |
|---|---|
| `backend/wasp/comm/` | LAN, serial and cloud ingestion; deduplication; mode control |
| `backend/wasp/state.py` | Shared sensor, CV and decision state |
| `backend/wasp/decision/rules.py` | Heat, gas, humidity and PPE risk rulebook |
| `backend/wasp/decision/engine.py` | 2 Hz stable decisions, deadband and event timing |
| `backend/wasp/vision/` | YOLO PPE detection and camera handling |
| `backend/wasp/actions/` | TTS and supervisor notifications |
| `backend/wasp/storage/db.py` | SQLite alerts and decisions |
| `backend/wasp/reports/` | Daily and on-demand PDF/text reports |
| `backend/wasp/web/` | Flask API and Site HMI |
| `firmware/xiao_sensor_node/src/wasp_ml.h` | On-device anomaly score, heat and gas forecasts, site replay |
| `backend/wasp/decision/advisory.py` | Turns the XIAO's ML fields into advisory early warnings, model status and lead time (never changes the decision) |
| `backend/wasp/web/static/js/edge_ai.js` | EDGE AI half of the Decision panel, header chip and compact strips |
| `backend/wasp/ml_log.py` | Per-sample CSV log for retraining (`data/ml/`) |
| `ml/` | Simulator, training and C export for the edge models |
| `backend/wasp/web/insights.py` | Read-only site insights: risk timeline (rebuilt from the decision log on start), safe time, PPE compliance, alarm counts, alert snapshots |

The dashboard uses `theme.js`, `camera_view.js` and `camera_fx.js` for skin selection and camera presentation, with `skins.css` and `addons.css` for the new look. `views.js` and `views.css` add the Rails and Showcase layouts by moving the same panels into a template, so nothing is duplicated and switching back restores the grid. `backend/wasp/reports/brand.py` draws report logos as vectors.

## Decision rules

| Input | LOW | MEDIUM | HIGH | CRITICAL |
|---|---|---|---|---|
| Heat index | Normal band | Moderate band | High band | Very high band |
| Gas | Below medium limit | Medium limit reached | High limit reached | High limit plus heat |
| PPE | Required PPE present | Lower-risk PPE issue or unverified vest | Helmet/harness issue or combined issue | Helmet/harness issue plus gas or critical heat |
| Sensor | Fresh | Fresh | Fresh | Fresh; stale suppresses environment risk |

## Mode control

| Mode | LAN | Cloud | Serial | Cloud copy |
|---|---|---|---|---|
| AUTO | Primary | Only when Cloud copy is ticked | USB serial backup | Optional |
| LAN | Primary only | Only when Cloud copy is ticked | USB serial backup | Optional |
| CLOUD | Off | Primary | Backup | Always on |
| SERIAL | Off | Off | Primary | Off |

AUTO: LAN first, USB serial backup; cloud only when the Cloud copy box is ticked.
