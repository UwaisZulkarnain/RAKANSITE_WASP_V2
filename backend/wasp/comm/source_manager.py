import os
import logging
import threading
import time
from pathlib import Path

import requests
from dotenv import load_dotenv


PRIORITY = ("lan", "cloud", "serial")
ALIVE_S = {"lan": 4, "cloud": 10, "serial": 6}
CLOUD_POLL_S = 1.0
CLOUD_BACKOFF_MAX_S = 10
CLOUD_TIMEOUT_S = 3
log = logging.getLogger("wasp.comm")


class SensorSourceManager:
    def __init__(self, apply_sample, root_dir=None, device_id="xiao-01"):
        self.apply_sample = apply_sample
        self.device_id = device_id
        self.root_dir = Path(root_dir or Path(__file__).resolve().parent.parent)
        load_dotenv(self.root_dir / ".env")
        self.supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
        self.supabase_key = os.getenv("SUPABASE_SECRET_KEY", "")
        self.cloud_enabled = bool(self.supabase_url and self.supabase_key)
        self.lock = threading.Lock()
        self.submit_lock = threading.Lock()
        self.stats = {
            source: {"last_rx": None, "rx_count": 0, "last_error": None}
            for source in PRIORITY
        }
        self.last_boot = {}
        self.last_applied_seq = {}
        self.seen_boots = set()
        self.dedup_dropped = 0
        self.last_sample = {"device_id": None, "boot_id": None, "seq": None}
        self.last_applied_source = None
        self.delivered_by = {source: 0 for source in PRIORITY}
        self.last_id = 0
        self.stop_event = threading.Event()
        self.session = requests.Session()

    def _alive_locked(self, source):
        last_rx = self.stats[source]["last_rx"]
        return last_rx is not None and time.monotonic() - last_rx <= ALIVE_S[source]

    def active_tier_locked(self):
        for source in PRIORITY:
            if self._alive_locked(source):
                return source
        return None

    def normalize(self, sample):
        if not isinstance(sample, dict):
            return None
        result = dict(sample)
        device_id = result.get("device_id")
        if device_id is not None and device_id != "xiao-01":
            return None
        for key in ("temperature", "humidity", "ml_risk"):
            if key in result and result[key] is not None:
                if not isinstance(result[key], (int, float)):
                    return None
        for key in ("gas_raw", "gas_mv", "motion", "alert", "rssi", "uptime_s", "ir", "sound"):
            if key in result and result[key] is not None:
                if not isinstance(result[key], (int, float)):
                    return None
        if "boot_id" in result and result["boot_id"] is not None:
            if not isinstance(result["boot_id"], int):
                return None
        if "seq" in result and result["seq"] is not None:
            if not isinstance(result["seq"], int):
                return None
        return result

    def submit(self, source, sample):
        if source not in self.stats:
            return False
        incoming = dict(sample) if isinstance(sample, dict) else sample
        if isinstance(incoming, dict) and incoming.get("device_id") is None:
            incoming["device_id"] = self.device_id
        normalized = self.normalize(incoming)
        if normalized is None or any(
            normalized.get(key) is None for key in ("device_id", "boot_id", "seq")
        ):
            with self.lock:
                self.stats[source]["last_error"] = "invalid or unknown device sample"
            return False

        with self.submit_lock:
            now = time.monotonic()
            device_id = normalized["device_id"]
            boot_id = normalized["boot_id"]
            seq = normalized["seq"]
            with self.lock:
                stats = self.stats[source]
                stats["last_rx"] = now
                stats["rx_count"] += 1
                stats["last_error"] = None

                previous_boot = self.last_boot.get(device_id)
                if previous_boot is not None and boot_id != previous_boot:
                    if boot_id in self.seen_boots:
                        self.dedup_dropped += 1
                        return False
                    self.last_boot[device_id] = boot_id
                    self.seen_boots.add(boot_id)
                elif previous_boot is None:
                    self.last_boot[device_id] = boot_id
                    self.seen_boots.add(boot_id)

                applied_seq = self.last_applied_seq.get((device_id, boot_id))
                if applied_seq is not None and seq <= applied_seq:
                    self.dedup_dropped += 1
                    return False

            mapped = dict(normalized)
            mapped.setdefault("motion", 0)
            mapped.setdefault("ir", 0)
            mapped.setdefault("sound", 0)
            mapped["gas_raw"] = mapped.get("gas_raw", mapped.get("gas_level", mapped.get("air_quality", 0)))
            mapped["gas_level"] = mapped["gas_raw"]
            mapped["air_quality"] = mapped["gas_raw"]
            mapped["alert"] = mapped.get("alert", mapped.get("alert_status", 0))
            mapped["alert_status"] = mapped["alert"]

            try:
                self.apply_sample(mapped)
            except Exception:
                log.exception("accepted %s sample could not be applied", source)
                raise

            with self.lock:
                self.last_applied_seq[(device_id, boot_id)] = seq
                self.last_sample = {"device_id": device_id, "boot_id": boot_id, "seq": seq}
                self.last_applied_source = source
                self.delivered_by[source] += 1
            return True

    def status(self):
        with self.lock:
            sources = {}
            for source in PRIORITY:
                last_rx = self.stats[source]["last_rx"]
                age = None if last_rx is None else max(0.0, time.monotonic() - last_rx)
                sources[source] = {
                    "alive": age is not None and age <= ALIVE_S[source],
                    "alive_s": ALIVE_S[source],
                    "last_rx_age_s": round(age, 2) if age is not None else None,
                    "rx_count": self.stats[source]["rx_count"],
                    "last_error": self.stats[source]["last_error"],
                }
            return {
                "active_tier": self.active_tier_locked(),
                "priority": list(PRIORITY),
                "sources": sources,
                "dedup_dropped": self.dedup_dropped,
                "last_sample": dict(self.last_sample),
                "last_applied_source": self.last_applied_source,
                "delivered_by": dict(self.delivered_by),
                "mqtt_enabled": os.getenv("WASP_MQTT", "0") == "1",
            }

    def auth_headers(self):
        headers = {"apikey": self.supabase_key}
        if self.supabase_key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {self.supabase_key}"
        return headers

    def poll_cloud(self, url=None):
        if not self.cloud_enabled and url is None:
            return
        endpoint = (url or f"{self.supabase_url}/rest/v1/sensor_readings").rstrip("/")
        backoff = 1
        while not self.stop_event.is_set():
            try:
                headers = self.auth_headers()
                if self.last_id == 0:
                    response = self.session.get(
                        endpoint,
                        params={"select": "*", "order": "id.desc", "limit": 1},
                        headers=headers,
                        timeout=CLOUD_TIMEOUT_S,
                    )
                    response.raise_for_status()
                    rows = response.json()
                    if rows:
                        row = rows[0]
                        self.last_id = int(row["id"])
                        ts = row.get("ts")
                        if ts:
                            import datetime as dt
                            parsed = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                            age = (dt.datetime.now(dt.timezone.utc) - parsed).total_seconds()
                            if age < 10:
                                self.submit("cloud", row)
                else:
                    response = self.session.get(
                        endpoint,
                        params={"id": f"gt.{self.last_id}", "select": "*", "order": "id.asc", "limit": 200},
                        headers=headers,
                        timeout=CLOUD_TIMEOUT_S,
                    )
                    response.raise_for_status()
                    rows = response.json()
                    for row in rows:
                        self.submit("cloud", row)
                        self.last_id = max(self.last_id, int(row["id"]))
                with self.lock:
                    self.stats["cloud"]["last_error"] = None
                backoff = 1
                time.sleep(CLOUD_POLL_S)
                continue
            except Exception as exc:
                with self.lock:
                    self.stats["cloud"]["last_error"] = type(exc).__name__
            time.sleep(min(backoff, CLOUD_BACKOFF_MAX_S))
            backoff = min(backoff * 2, CLOUD_BACKOFF_MAX_S)
