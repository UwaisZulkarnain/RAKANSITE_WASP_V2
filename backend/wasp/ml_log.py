"""Logs every new XIAO sample (plus the camera summary and current risk) to data/ml/ as CSV.

One file per day: sensor_log_YYYY-MM-DD.csv. Real data for retraining the edge models later.
Replay samples are kept but marked sim=1 so they can be filtered out.
"""
import csv
import logging
import threading
import time
from datetime import datetime
from pathlib import Path

from wasp.decision.rules import heat_index_c

log = logging.getLogger("wasp.mllog")

ITEMS = ("helmet", "vest", "goggles", "gloves")
COLUMNS = ["ts", "boot_id", "seq", "temperature", "humidity", "heat_index", "gas_raw", "gas_mv", "motion", "dht_ok",
           "ml", "anom", "anf", "hi5", "g5", "sim", "simt", "risk", "persons"] + [f"{i}_missing" for i in ITEMS]


class MlLogger:
    def __init__(self, store, data_dir, clock=time.time):
        self.store = store
        self.dir = Path(data_dir) / "ml"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self._last = None

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="ml-log").start()
        return self

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("ml log tick failed")
            time.sleep(1.0)

    def path_for(self, ts):
        return self.dir / f"sensor_log_{datetime.fromtimestamp(ts).strftime('%Y-%m-%d')}.csv"

    def tick(self):
        s = self.store.sensor() or {}
        key = (s.get("boot_id"), s.get("seq"))
        if key[1] is None or key == self._last:
            return False
        self._last = key
        cv = self.store.cv() or {}
        decision = self.store.decision() or {}
        persons = [p for p in (cv.get("persons") or []) if not p.get("too_far")] if cv.get("online") else []
        temp, hum = s.get("temperature"), s.get("humidity")
        hi = heat_index_c(temp, hum) if isinstance(temp, (int, float)) else None
        ts = self.clock()
        row = [datetime.fromtimestamp(ts).isoformat(timespec="seconds"), s.get("boot_id"), s.get("seq"), temp, hum, hi,
               s.get("gas_raw"), s.get("gas_mv"), s.get("motion"), s.get("dht_ok"), s.get("ml"), s.get("anom"),
               s.get("anf"), s.get("hi5"), s.get("g5"), s.get("sim"), s.get("simt"), decision.get("risk"),
               len(persons) if cv.get("online") else None]
        row += [sum(1 for p in persons if (p.get("items") or {}).get(i) == "missing") for i in ITEMS]
        path = self.path_for(ts)
        new = not path.exists()
        with path.open("a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(COLUMNS)
            w.writerow(["" if v is None else v for v in row])
        return True
