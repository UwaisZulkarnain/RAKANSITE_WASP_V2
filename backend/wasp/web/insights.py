"""Site insights for the Rails and Showcase views.

Reads the live store, the alerts table and the decision log (never writes to any of them)
and keeps: risk timeline for the last hour, time working safe since the last HIGH, PPE
compliance for today, a shift summary, and a small snapshot for each risk event.

The engine re-logs RISK_HIGH every 30 s while an alarm stays on, so the summary counts
alarms (each time risk rises to that level), not log rows.
"""
import json
import logging
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2

log = logging.getLogger("wasp.insights")

LEVEL = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
ITEMS = ("helmet", "vest", "goggles", "gloves")
PRIMARY = ("helmet", "vest")
SNAP_TYPES = ("RISK_MEDIUM", "RISK_HIGH", "RISK_CRITICAL")
ALARM_TYPES = ("RISK_HIGH", "RISK_CRITICAL")
WINDOW_S = 3600
EPISODE_GAP_S = 180
SEED_HOLD_S = 90
SEED_ROWS = 600
KEEP_DAYS = 7
SNAP_WIDTH = 320


def _midnight(ts):
    d = datetime.fromtimestamp(ts)
    return datetime(d.year, d.month, d.day).timestamp()


def _parse(stamp):
    try:
        return datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp()
    except (TypeError, ValueError):
        return None


class Insights:
    def __init__(self, store, db, data_dir, clock=time.time):
        self.store = store
        self.db = db
        self.clock = clock
        self.snap_dir = Path(data_dir) / "snapshots"
        self.stats_dir = Path(data_dir) / "insights"
        self.snap_dir.mkdir(parents=True, exist_ok=True)
        self.stats_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._segments = deque()
        self._started = clock()
        self._last_tick = None
        self._last_alert_id = self._max_alert_id()
        self._count_id = 0
        self._counts_at = 0.0
        self._saved_at = 0.0
        self._alarm = False
        self._last_alarm_end = None
        self._new_day(self._started)
        self._load_day()
        self._seed_last_alarm()
        self._seed_timeline()
        self._thread = None

    def start(self):
        self.purge_old_snapshots()
        self._thread = threading.Thread(target=self._run, daemon=True, name="insights")
        self._thread.start()
        return self

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("insights tick failed")
            time.sleep(1.0)

    def _new_day(self, now):
        self._day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        self._present_s = 0.0
        self._full_s = 0.0
        self._ok_s = {i: 0.0 for i in ITEMS}
        self._miss_s = {i: 0.0 for i in ITEMS}
        self._people = set()
        self._hour_alarm_s = {}
        self._best_safe_s = 0.0
        self._episodes = {"high": 0, "medium": 0}
        self._prev_alert = None

    def _stats_path(self):
        return self.stats_dir / (self._day + ".json")

    def _load_day(self):
        path = self._stats_path()
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data.get("day") != self._day:
            return
        self._present_s = float(data.get("present_s", 0))
        self._full_s = float(data.get("full_s", 0))
        for i in ITEMS:
            self._ok_s[i] = float((data.get("ok_s") or {}).get(i, 0))
            self._miss_s[i] = float((data.get("miss_s") or {}).get(i, 0))
        self._people = set(map(str, data.get("people") or []))
        self._hour_alarm_s = {int(k): float(v) for k, v in (data.get("hour_alarm_s") or {}).items()}
        self._best_safe_s = float(data.get("best_safe_s", 0))

    def save(self):
        data = {
            "day": self._day,
            "present_s": round(self._present_s, 1),
            "full_s": round(self._full_s, 1),
            "ok_s": {k: round(v, 1) for k, v in self._ok_s.items()},
            "miss_s": {k: round(v, 1) for k, v in self._miss_s.items()},
            "people": sorted(self._people)[:5000],
            "hour_alarm_s": {str(k): round(v, 1) for k, v in self._hour_alarm_s.items()},
            "best_safe_s": round(self._best_safe_s, 1),
        }
        tmp = self._stats_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self._stats_path())

    def _max_alert_id(self):
        try:
            rows = self.db.query("SELECT MAX(id) AS m FROM alerts")
            return int(rows[0]["m"] or 0) if rows else 0
        except Exception:
            return 0

    def _seed_last_alarm(self):
        today = datetime.fromtimestamp(self._started).strftime("%Y-%m-%d 00:00:00")
        try:
            rows = self.db.query(
                "SELECT timestamp FROM alerts WHERE timestamp >= ? AND alert_type IN ('RISK_HIGH', 'RISK_CRITICAL') "
                "ORDER BY id DESC LIMIT 1", (today,))
        except Exception:
            rows = []
        if rows:
            self._last_alarm_end = _parse(rows[0]["timestamp"])

    def _seed_timeline(self):
        """Rebuild the last hour from the decision log, so a restart does not blank the strip.
        A logged level holds until the next row, at most SEED_HOLD_S (longer gaps stay unknown)."""
        start = self._started - WINDOW_S
        try:
            rows = self.db.query(
                "SELECT timestamp, risk_level FROM agent_decisions ORDER BY id DESC LIMIT ?", (SEED_ROWS,))
        except Exception:
            return
        points = []
        for row in reversed(rows):
            ts = _parse(row["timestamp"])
            if ts is not None and start <= ts < self._started:
                points.append((ts, LEVEL.get(row["risk_level"], 0)))
        segs = self._segments
        for i, (ts, level) in enumerate(points):
            nxt = points[i + 1][0] if i + 1 < len(points) else self._started
            end = min(nxt if nxt - ts <= SEED_HOLD_S else ts + SEED_HOLD_S, self._started)
            if end <= ts:
                continue
            if segs and segs[-1][2] == level and ts - segs[-1][1] <= 3:
                segs[-1][1] = max(segs[-1][1], end)
            else:
                segs.append([ts, end, level])

    def _refresh_counts(self, now):
        if now - self._counts_at < 5:
            return
        self._counts_at = now
        today = datetime.fromtimestamp(now).strftime("%Y-%m-%d 00:00:00")
        try:
            rows = self.db.query(
                "SELECT id, timestamp, alert_type FROM alerts WHERE id > ? AND timestamp >= ? "
                "AND alert_type LIKE 'RISK_%' ORDER BY id", (self._count_id, today))
        except Exception:
            return
        for row in rows:
            self._count_id = int(row["id"])
            self._count_alert(row["alert_type"], _parse(row["timestamp"]))

    def _count_alert(self, kind, ts):
        prev_kind, prev_ts = self._prev_alert or (None, None)
        gap = ts is None or prev_ts is None or ts - prev_ts > EPISODE_GAP_S
        if kind in ALARM_TYPES:
            if prev_kind not in ALARM_TYPES or gap:
                self._episodes["high"] += 1
        elif kind == "RISK_MEDIUM":
            if prev_kind != "RISK_MEDIUM" or gap:
                self._episodes["medium"] += 1
        self._prev_alert = (kind, ts)

    def tick(self):
        now = self.clock()
        with self._lock:
            dt = 0.0 if self._last_tick is None else max(0.0, min(2.0, now - self._last_tick))
            self._last_tick = now
            day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
            if day != self._day:
                self.save()
                self._new_day(now)
            decision = self.store.decision()
            level = LEVEL.get((decision or {}).get("risk"), 0) if decision else -1
            self._sample_timeline(now, dt, level)
            self._sample_safety(now, dt, level)
            self._sample_ppe(dt)
            self._refresh_counts(now)
            if now - self._saved_at >= 30:
                self._saved_at = now
                try:
                    self.save()
                except OSError:
                    log.warning("could not save insights")
        self._snapshot_new_alerts()

    def _sample_timeline(self, now, dt, level):
        segs = self._segments
        if segs and segs[-1][2] == level and now - segs[-1][1] <= 3:
            segs[-1][1] = now
        else:
            segs.append([now - (dt or 1.0), now, level])
        while segs and segs[0][1] < now - WINDOW_S:
            segs.popleft()

    def _sample_safety(self, now, dt, level):
        alarm = level >= 2
        if alarm:
            hour = datetime.fromtimestamp(now).hour
            self._hour_alarm_s[hour] = self._hour_alarm_s.get(hour, 0.0) + dt
            if not self._alarm:
                self._best_safe_s = max(self._best_safe_s, self._safe_seconds(now - dt))
        elif self._alarm:
            self._last_alarm_end = now
        self._alarm = alarm
        if not alarm:
            self._best_safe_s = max(self._best_safe_s, self._safe_seconds(now))

    def _safe_start(self, now):
        start = self._last_alarm_end if self._last_alarm_end is not None else self._started
        return max(start, _midnight(now))

    def _safe_seconds(self, now):
        return max(0.0, now - self._safe_start(now))

    def _sample_ppe(self, dt):
        if dt <= 0:
            return
        cv = self.store.cv()
        if not cv.get("online"):
            return
        for p in cv.get("persons") or []:
            if p.get("too_far") or p.get("status") == "TOO_FAR":
                continue
            items = p.get("items") or {}
            self._present_s += dt
            missing = False
            for item in ITEMS:
                state = items.get(item)
                if state == "worn":
                    self._ok_s[item] += dt
                elif state == "missing":
                    self._miss_s[item] += dt
                    missing = True
            if not missing:
                self._full_s += dt
            key = p.get("track_id") if p.get("track_id") is not None else p.get("id")
            if key is not None and len(self._people) < 5000:
                self._people.add(str(key))

    def _snapshot_new_alerts(self):
        try:
            rows = self.db.query(
                "SELECT id, alert_type FROM alerts WHERE id > ? ORDER BY id LIMIT 20", (self._last_alert_id,))
        except Exception:
            return
        for row in rows:
            self._last_alert_id = max(self._last_alert_id, int(row["id"]))
            if row["alert_type"] in SNAP_TYPES:
                self.save_snapshot(int(row["id"]))

    def snapshot_path(self, alert_id):
        return self.snap_dir / f"{int(alert_id)}.jpg"

    def has_snapshot(self, alert_id):
        try:
            return self.snapshot_path(alert_id).exists()
        except (TypeError, ValueError):
            return False

    def save_snapshot(self, alert_id):
        frame, meta, _ = self.store.live()
        if frame is None:
            return False
        img = frame.copy()
        for p in (meta or {}).get("persons") or []:
            zones = p.get("zones") or {}
            for item, state in (p.get("items") or {}).items():
                if state != "missing":
                    continue
                color = (40, 40, 214) if item in PRIMARY else (0, 196, 245)
                for z in zones.get(item) or []:
                    x1, y1, x2, y2 = (int(v) for v in z[:4])
                    cv2.rectangle(img, (x1, y1), (x2, y2), color, 3)
        h, w = img.shape[:2]
        if w > SNAP_WIDTH:
            img = cv2.resize(img, (SNAP_WIDTH, max(1, round(h * SNAP_WIDTH / w))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 78])
        if not ok:
            return False
        self.snapshot_path(alert_id).write_bytes(buf.tobytes())
        return True

    def purge_old_snapshots(self):
        cutoff = self.clock() - KEEP_DAYS * 86400
        for path in self.snap_dir.glob("*.jpg"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass

    def snapshot(self):
        with self._lock:
            now = self.clock()
            start = now - WINDOW_S
            segments = [[round(max(s, start) - now, 1), round(e - now, 1), lvl]
                        for s, e, lvl in self._segments if e > start]
            safe_now = 0.0 if self._alarm else self._safe_seconds(now)
            since = None if self._alarm else datetime.fromtimestamp(self._safe_start(now)).strftime("%H:%M:%S")

            def pct(ok, miss):
                total = ok + miss
                return round(100 * ok / total) if total >= 5 else None

            items = {i: pct(self._ok_s[i], self._miss_s[i]) for i in ITEMS}
            overall = round(100 * self._full_s / self._present_s) if self._present_s >= 5 else None
            missed = max(ITEMS, key=lambda i: self._miss_s[i])
            worst = max(self._hour_alarm_s, key=self._hour_alarm_s.get) if self._hour_alarm_s else None
            return {
                "now": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
                "timeline": {"window_s": WINDOW_S, "segments": segments},
                "safe": {
                    "alarm": self._alarm,
                    "current_s": int(safe_now),
                    "best_today_s": int(max(self._best_safe_s, safe_now)),
                    "since": since,
                },
                "compliance": {"overall": overall, "items": items, "observed_s": int(self._present_s)},
                "summary": {
                    "people_seen": len(self._people),
                    "alerts_high": self._episodes["high"],
                    "alerts_medium": self._episodes["medium"],
                    "most_missed": missed if self._miss_s[missed] >= 5 else None,
                    "worst_hour": None if worst is None else f"{worst:02d}:00\u2013{(worst + 1) % 24:02d}:00",
                },
            }
