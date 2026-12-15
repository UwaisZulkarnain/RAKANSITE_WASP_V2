"""Early warnings from the XIAO's edge models: anomaly flag and 5 min forecasts.

Advisory only. The rulebook still makes every LOW/MEDIUM/HIGH/CRITICAL decision;
this module never touches the decision, the voice or the alarm.
"""
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from wasp.decision.rules import heat_index_c

log = logging.getLogger("wasp.advisory")

HORIZON_MIN = 5
ETA_MAX_MIN = 10
WARN_ON, WARN_OFF = 2, 3
LOG_COOLDOWN_S = 120
SIM_RESEND_S = 5
WARM_S = 120 + 31 * 10
LEAD_EXPIRE_S = 900
STATS_EVERY_S = 10
MODEL_HEADER = Path(__file__).resolve().parents[3] / "firmware" / "xiao_sensor_node" / "src" / "wasp_ml_model.h"


def read_threshold(path=MODEL_HEADER):
    """The anomaly limit compiled into the XIAO, read from the generated model header."""
    try:
        m = re.search(r"WASP_ANOM_THRESHOLD = ([-+0-9.e]+)f", Path(path).read_text(encoding="utf-8"))
        return float(m.group(1)) if m else None
    except OSError:
        return None


def eta_minutes(now, in5, threshold):
    """Minutes until the forecast trend reaches threshold, or None if not rising towards it soon."""
    if now is None or in5 is None or now >= threshold or in5 <= now:
        return None
    eta = HORIZON_MIN * (threshold - now) / (in5 - now)
    return round(eta, 1) if eta <= ETA_MAX_MIN else None


def forecast_warning(now, in5, levels):
    for level, threshold in levels:
        eta = eta_minutes(now, in5, threshold)
        if eta is not None:
            return {"level": level, "threshold": threshold, "eta_min": eta}
    return None


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class Advisory:
    def __init__(self, store, db, th, serial=None, clock=time.monotonic):
        self.store = store
        self.db = db
        self.th = th
        self.serial = serial
        self.clock = clock
        self.sim_requested = False
        self._lock = threading.Lock()
        self._last_key = None
        self._runs = {"heat": [0, 0, None], "gas": [0, 0, None]}
        self._logged = {}
        self._active = set()
        self._sim_sent_at = None
        self.threshold = read_threshold()
        self._pending = {}
        self._lead_clock_sim = None
        self._last_lead = None
        self._leads = {"day": None, "count": 0, "best": None}
        self._today = {"anomalies": 0, "forecasts": 0}
        self._stats_at = None
        self._current = self._empty()

    @staticmethod
    def _empty():
        return {"ready": False, "status": "offline", "warm_s": None, "sim": False, "sim_time": None,
                "anomaly": {"active": False, "score": None, "threshold": None},
                "heat": {"now": None, "in5": None, "warn": None}, "gas": {"now": None, "in5": None, "warn": None}}

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="advisory").start()
        return self

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("advisory tick failed")
            time.sleep(1.0)

    def current(self):
        with self._lock:
            leads = self._leads
            return {**self._current, "sim_requested": self.sim_requested, "lead": self._last_lead,
                    "today": {**self._today, "leads": leads["count"], "best_lead_min": leads["best"]}}

    def set_sim(self, on):
        self.sim_requested = bool(on)
        self._sim_sent_at = None
        return self._send_sim()

    def _send_sim(self):
        if self.serial is None:
            return False
        self._sim_sent_at = self.clock()
        return bool(self.serial.send("SIM ON" if self.sim_requested else "SIM OFF"))

    def tick(self):
        sensor = self.store.sensor() or {}
        sim_actual = bool(sensor.get("sim"))
        if sim_actual != self.sim_requested and (
                self._sim_sent_at is None or self.clock() - self._sim_sent_at >= SIM_RESEND_S):
            self._send_sim()
        now = self.clock()
        if self._stats_at is None or now - self._stats_at >= STATS_EVERY_S:
            self._stats_at = now
            self._refresh_today()
        key = (sensor.get("boot_id"), sensor.get("seq"))
        if key == self._last_key:
            return
        self._last_key = key
        self.update(sensor)

    def _refresh_today(self):
        today = datetime.now().strftime("%Y-%m-%d 00:00:00")
        try:
            rows = self.db.query("SELECT alert_type, details FROM alerts WHERE timestamp >= ? AND alert_type LIKE 'ML_%'",
                                 (today,))
        except Exception:
            return
        real = [r for r in rows if not str(r.get("details") or "").startswith("[SIM]")]
        counts = {"anomalies": sum(r.get("alert_type") == "ML_ANOMALY" for r in real),
                  "forecasts": sum(r.get("alert_type") == "ML_FORECAST" for r in real)}
        with self._lock:
            self._today = counts

    def update(self, sensor):
        age = _num(sensor.get("age_s"))
        fresh = age is not None and age <= self.th.sensor_stale_s
        ready = fresh and sensor.get("ml") == 1
        sim = bool(sensor.get("sim"))
        simt = _num(sensor.get("simt"))
        result = self._empty()
        status = "ready" if ready else ("warming" if fresh and sensor.get("ml") == 0 else "offline")
        uptime = _num(sensor.get("uptime_s"))
        warm_s = max(0, int(WARM_S - uptime)) if status == "warming" and not sim and uptime is not None else None
        result.update(ready=ready, status=status, warm_s=warm_s, sim=sim,
                      sim_time=f"{int(simt) // 3600 % 24:02d}:{int(simt) // 60 % 60:02d}" if sim and simt is not None else None)
        result["anomaly"]["threshold"] = self.threshold
        if ready:
            temp, hum = _num(sensor.get("temperature")), _num(sensor.get("humidity"))
            hi_now = heat_index_c(temp, hum) if temp is not None else None
            gas_now = _num(sensor.get("gas_raw"))
            hi5, g5 = _num(sensor.get("hi5")), _num(sensor.get("g5"))
            th = self.th
            heat_warn = self._debounce("heat", forecast_warning(
                hi_now, hi5, [("CRITICAL", th.hi_very_high_c), ("HIGH", th.hi_high_c), ("MEDIUM", th.hi_moderate_c)]))
            gas_warn = self._debounce("gas", forecast_warning(
                gas_now, g5, [("HIGH", th.gas_high), ("MEDIUM", th.gas_medium)]))
            result["anomaly"] = {"active": sensor.get("anf") == 1, "score": _num(sensor.get("anom")),
                                 "threshold": self.threshold}
            result["heat"] = {"now": hi_now, "in5": hi5, "warn": heat_warn}
            result["gas"] = {"now": gas_now, "in5": g5, "warn": gas_warn}
            self._log_edges(result)
            decision = self.store.decision() or {}
            rule_hi = _num(decision.get("heat_index_c"))
            self._track_leads(sim, simt, {"heat": rule_hi if rule_hi is not None else hi_now, "gas": gas_now},
                              {"heat": heat_warn, "gas": gas_warn},
                              {"heat": {"CRITICAL": th.hi_very_high_c, "HIGH": th.hi_high_c, "MEDIUM": th.hi_moderate_c},
                               "gas": {"HIGH": th.gas_high, "MEDIUM": th.gas_medium}})
        else:
            for run in self._runs.values():
                run[:] = [0, 0, None]
            self._active = set()
            self._pending = {}
        with self._lock:
            self._current = result
        return result

    def _track_leads(self, sim, simt, values, warns, limits):
        """When a forecast came true, record how long before the rules it warned (sim minutes in replay)."""
        t = simt if sim and simt is not None else self.clock()
        if self._lead_clock_sim != sim:
            self._lead_clock_sim, self._pending = sim, {}
        for name, warn in warns.items():
            if warn:
                self._pending.setdefault((name, warn["level"]), t)
        for (name, level), since in list(self._pending.items()):
            value = values[name]
            if t < since or t - since > LEAD_EXPIRE_S:
                del self._pending[(name, level)]
            elif value is not None and value >= limits[name][level]:
                del self._pending[(name, level)]
                lead_min = round((t - since) / 60.0, 1)
                if lead_min <= 0:
                    continue
                day = datetime.now().strftime("%Y-%m-%d")
                with self._lock:
                    self._last_lead = {"what": name, "level": level, "lead_min": lead_min, "sim": sim,
                                       "at": datetime.now().strftime("%H:%M")}
                    if not sim:
                        if self._leads["day"] != day:
                            self._leads = {"day": day, "count": 0, "best": None}
                        self._leads["count"] += 1
                        self._leads["best"] = max(lead_min, self._leads["best"] or 0)

    def _debounce(self, name, warn):
        run = self._runs[name]
        if warn is not None:
            run[0], run[1] = run[0] + 1, 0
            if run[0] >= WARN_ON or run[2] is not None:
                run[2] = warn
        else:
            run[0], run[1] = 0, run[1] + 1
            if run[1] >= WARN_OFF:
                run[2] = None
        return run[2]

    def _log_edges(self, result):
        """Log an event when an anomaly or a HIGH/CRITICAL forecast starts (not every sample)."""
        prefix = "[SIM] " if result["sim"] else ""
        active = {}
        if result["anomaly"]["active"]:
            score = result["anomaly"]["score"]
            active["anomaly"] = ("ML_ANOMALY", f"{prefix}Unusual sensor pattern, check the area"
                                 + (f" (score {score:.0f})" if score else ""))
        for name, label, unit, fmt in (("heat", "Heat index", " C", "{:.1f}"), ("gas", "Gas", "", "{:.0f}")):
            warn = result[name]["warn"]
            if warn and warn["level"] in ("HIGH", "CRITICAL"):
                value = fmt.format(result[name]["in5"]) + unit
                active[f"{name}:{warn['level']}"] = (
                    "ML_FORECAST",
                    f"{prefix}{label} forecast: {warn['level']} in about {max(1, round(warn['eta_min']))} min ({value} in 5 min)")
        for key, (kind, details) in active.items():
            if key not in self._active:
                self._log(key, kind, details)
        self._active = set(active)

    def _log(self, key, kind, details):
        now = self.clock()
        if now - self._logged.get(key, float("-inf")) < LOG_COOLDOWN_S:
            return
        self._logged[key] = now
        try:
            self.db.log_alert(kind, details)
        except Exception:
            log.exception("could not log %s", kind)
