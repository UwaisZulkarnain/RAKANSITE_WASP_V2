# WASP edge ML

Rules make every safety decision. These models only predict, and they run on the XIAO itself, so the site keeps its early warnings even when the laptop or the network is down.

| Model | What it does | Trained on |
|---|---|---|
| Anomaly (Elliptic Envelope, Mahalanobis distance) | Flags readings that don't look like a normal site: a gas jump still under the alarm line, a steam burst, a dead or stuck sensor | Normal data only, no labels |
| Heat forecast (6-tree random forest) | Heat index 5 min ahead | The real value 5 min later |
| Gas forecast (6-tree random forest) | Gas reading 5 min ahead | The real value 5 min later |

The anomaly model judges change and deviation from the last 5 minutes, not raw values, so the same model works on an outdoor site and in an air-conditioned room.

## Data

There is no real construction-site data yet, so `simulate.py` builds 35 site days at 10 s steps:

- Kuala Lumpur climate: about 23 C at dawn to 33 C mid-afternoon, about 96 % humidity in the morning, rain cool-downs, clouds breaking
- site layer: sun on the site, work-hours motion
- gas: our own MQ-2 behaviour (baseline around 1300 raw, small noise, reads higher in humid air)
- labelled hazard events: gas plumes, slow leaks, steam bursts, sensor faults (labels are only used to score the models)

Every new XIAO sample is also logged by the backend to `data\ml\sensor_log_YYYY-MM-DD.csv`, so real data can replace the simulation later.

## Results (simulated test days 28-34, split by time)

- Anomaly: 21/21 test events caught, median 30 s to detect, 0.14 false alarms per day
- Heat forecast: 0.84 C error when heat is moving vs 1.01 C for "nothing changes"
- Gas forecast: 169 error when gas is moving vs 272 for "nothing changes"

## Run it

```
.venv\Scripts\python.exe ml\simulate.py
.venv\Scripts\python.exe ml\train.py --plots
```

`train.py` needs scikit-learn (and matplotlib for `--plots`). It rewrites `firmware\xiao_sensor_node\src\wasp_ml_model.h` and `ml\out\metrics.json`; reflash the XIAO after retraining.

## Site replay (demo)

The SITE REPLAY button on the dashboard (or `R`) makes the XIAO play a 4 hour simulated site day (11:00 to 15:00) at 30x speed through its real on-board models: a steam burst at 11:10, a gas plume at 11:40 (anomaly, still under the gas limit), the heat index crossing HIGH around 12:50 and a slow gas leak crossing MEDIUM around 13:56. The forecasts warn several minutes before the rules do. The header shows a SIM badge, replay data never goes to Supabase, and logged events start with [SIM].
