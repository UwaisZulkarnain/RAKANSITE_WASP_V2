import logging
import threading
import time
from datetime import datetime, timezone

import requests


log = logging.getLogger("wasp.comm")


class ModeController:
    MODES = {"AUTO", "LAN", "CLOUD", "SERIAL"}
    CHANNELS = {"serial", "lan", "row"}
    APPLY_TIMEOUT_S = 12.0
    RETRY_INTERVAL_S = 2.0
    TICK_INTERVAL_S = 2.0

    def __init__(
        self,
        device_id,
        manager,
        serial,
        cloud_sync_enabled=False,
        clock=time.time,
        monotonic=time.monotonic,
        start_worker=False,
    ):
        self.device_id = device_id
        self.manager = manager
        self.serial = serial
        self.clock = clock
        self.monotonic = monotonic
        key_has_required_prefix = manager.supabase_key.startswith("sb_secret_")
        self.cloud_enabled = (
            cloud_sync_enabled and manager.cloud_enabled and key_has_required_prefix
        )
        self.lock = threading.RLock()
        self.requested = None
        self.actual = {"mode": None, "copy": None, "mrev": None}
        self.state = "idle"
        self.started_at = None
        self.reason = None
        self.last_rev = 0
        self.row_rev = 0
        self.row_ok = False
        self.row_warning = not self.cloud_enabled
        self.cloud_error = None
        self.serial_sent = False
        self.channels = set(self.CHANNELS)
        self.next_retry_at = None
        self.stop_event = threading.Event()
        self.last_cloud_row = None

        if self.cloud_enabled:
            self._load_cloud_config()

        if start_worker:
            self.worker = threading.Thread(
                target=self._retry_loop, daemon=True, name="mode-controller"
            )
            self.worker.start()

    def _config_url(self):
        return f"{self.manager.supabase_url}/rest/v1/device_config"

    def _load_cloud_config(self):
        try:
            response = self.manager.session.get(
                self._config_url(),
                params={
                    "device_id": f"eq.{self.device_id}",
                    "select": "mode,copy,rev",
                    "limit": 1,
                },
                headers=self.manager.auth_headers(),
                timeout=3,
            )
            response.raise_for_status()
            rows = response.json()
        except (requests.RequestException, ValueError):
            log.warning("could not load device mode row", exc_info=True)
            self.row_warning = True
            return

        if not isinstance(rows, list) or (rows and not isinstance(rows[0], dict)):
            log.warning("cloud device mode row has invalid shape")
            self.row_warning = True
            return

        self.row_ok = True
        self.row_warning = False
        if rows:
            rev = rows[0].get("rev", 0)
            if isinstance(rev, int) and rev >= 0:
                self.row_rev = rev
                self.last_rev = rev

    def _next_revision_locked(self):
        epoch_rev = int(self.clock()) - 1_765_000_000
        return max(self.last_rev + 1, epoch_rev, self.row_rev + 1)

    def set_mode(self, mode, copy, channels=None):
        if not isinstance(mode, str) or mode.upper() not in self.MODES:
            raise ValueError("mode must be AUTO, LAN, CLOUD, or SERIAL")
        if type(copy) is not bool:
            raise ValueError("copy must be a boolean")
        if channels is None:
            selected_channels = set(self.CHANNELS)
        elif (
            not isinstance(channels, (list, tuple, set))
            or any(not isinstance(channel, str) for channel in channels)
            or not set(channels).issubset(self.CHANNELS)
        ):
            raise ValueError("channels must be a subset of serial, lan, row")
        else:
            selected_channels = set(channels)

        now = self.monotonic()
        with self.lock:
            rev = self._next_revision_locked()
            self.last_rev = rev
            self.requested = {"mode": mode.upper(), "copy": copy, "rev": rev}
            self.channels = selected_channels
            self.state = "applying"
            self.started_at = now
            self.reason = None
            self.next_retry_at = now + self.RETRY_INTERVAL_S
            self.serial_sent = False
            self.cloud_error = None

        self._deliver()
        return self.status()

    def _retry_loop(self):
        while not self.stop_event.wait(self.TICK_INTERVAL_S):
            self.tick()

    def stop(self):
        self.stop_event.set()

    def tick(self, now=None):
        now = self.monotonic() if now is None else now
        with self.lock:
            if self.state != "applying" or self.started_at is None:
                return
            elapsed = max(0.0, now - self.started_at)
            if elapsed >= self.APPLY_TIMEOUT_S:
                self.state = "failed"
                if self.reason is None:
                    self.reason = "No matching device sample before timeout"
                return
            if self.next_retry_at is None or now < self.next_retry_at:
                return
            self.next_retry_at = now + self.RETRY_INTERVAL_S
        self._deliver()

    def _should_write_row(self, requested, actual, channels):
        return (
            "row" in channels
            and (requested["mode"] == "CLOUD" or actual.get("mode") == "CLOUD")
        )

    def _deliver(self):
        with self.lock:
            requested = dict(self.requested) if self.requested else None
            channels = set(self.channels)
            actual = dict(self.actual)
        if requested is None:
            return

        if "serial" in channels:
            try:
                sent = self.serial.send(
                    "MODE {} {} {}".format(
                        requested["mode"], int(requested["copy"]), requested["rev"]
                    )
                )
            except (OSError, requests.RequestException) as exc:
                log.exception("could not send mode over serial")
                sent = False
                self._set_reason("Serial delivery failed ({})".format(type(exc).__name__))
            with self.lock:
                if self.requested == requested:
                    self.serial_sent = bool(sent)

        if self._should_write_row(requested, actual, channels):
            self._upsert_row(requested)

    def _set_reason(self, reason):
        with self.lock:
            if self.state == "applying":
                self.reason = reason

    def _upsert_row(self, requested):
        if not self.cloud_enabled:
            with self.lock:
                self.row_ok = False
                self.row_warning = True
            return

        payload = {
            "device_id": self.device_id,
            "mode": requested["mode"],
            "copy": requested["copy"],
            "rev": requested["rev"],
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        try:
            response = self.manager.session.post(
                self._config_url(),
                params={"on_conflict": "device_id"},
                json=payload,
                headers={
                    **self.manager.auth_headers(),
                    "Content-Type": "application/json",
                    "Prefer": "resolution=merge-duplicates,return=minimal",
                },
                timeout=3,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            log.exception("could not upsert device mode row")
            with self.lock:
                self.row_ok = False
                self.row_warning = True
                self.cloud_error = type(exc).__name__
                self.reason = "Cloud mode row update failed ({})".format(type(exc).__name__)
            return

        with self.lock:
            self.row_ok = True
            self.row_warning = False
            self.cloud_error = None
            self.row_rev = max(self.row_rev, requested["rev"])
            self.last_cloud_row = {
                "mode": requested["mode"],
                "copy": requested["copy"],
                "rev": requested["rev"],
            }

    def observe_sample(self, sensor):
        if not isinstance(sensor, dict):
            return
        mode = sensor.get("mode")
        mrev = sensor.get("mrev")
        if mode not in self.MODES:
            return
        with self.lock:
            self.actual = {
                "mode": mode,
                "copy": sensor.get("copy"),
                "mrev": mrev,
            }
            if isinstance(mrev, int) and mrev >= 0:
                self.last_rev = max(self.last_rev, mrev)
            if self.state != "applying" or self.requested is None:
                return
            requested = self.requested
            copy_matches = (
                requested["mode"] in ("CLOUD", "SERIAL")
                or sensor.get("copy") == requested["copy"]
            )
            if (
                mode == requested["mode"]
                and copy_matches
                and isinstance(mrev, int)
                and mrev >= requested["rev"]
            ):
                self.state = "ok"
                self.reason = None

    def lan_response(self):
        with self.lock:
            requested = self.requested or {"mode": "AUTO", "copy": False, "rev": 0}
            command = {
                "mode": requested["mode"],
                "copy": requested["copy"],
                "rev": requested["rev"],
            }
        return {"cmd": command, **command}

    def status(self, sensor=None, comm=None):
        self.observe_sample(sensor)
        comm = comm if isinstance(comm, dict) else self.manager.status()
        sensor = sensor if isinstance(sensor, dict) else {}
        sources = comm.get("sources") or {}
        with self.lock:
            requested = dict(self.requested) if self.requested else None
            actual = dict(self.actual)
            state = self.state
            elapsed = (
                max(0.0, self.monotonic() - self.started_at)
                if self.started_at is not None else 0.0
            )
            reason = self.reason
            row_ok = self.row_ok
            row_warning = self.row_warning
            serial_sent = self.serial_sent
            cloud_error = self.cloud_error
            selected_mode = requested["mode"] if requested else None
            selected_copy = requested["copy"] if requested else None
            selected_rev = requested["rev"] if requested else None

        serial_alive = bool((sources.get("serial") or {}).get("alive"))
        active_or_requested = {actual.get("mode"), selected_mode}
        warnings = []
        if row_warning:
            warnings.append("Cloud mode row unavailable (check SUPABASE_SECRET_KEY)")
        if "SERIAL" in active_or_requested:
            warnings.append("WiFi is off on the XIAO. Only USB can switch it back.")
        if "CLOUD" in active_or_requested and not serial_alive:
            warnings.append("No cable: mode changes go through the Supabase mode row.")

        cloud_age = sensor.get("cl_age")
        cloud_age = (
            float(cloud_age) if isinstance(cloud_age, (int, float)) and cloud_age >= 0
            else None
        )
        cloud_count = sensor.get("cl_ok")
        cloud_count = cloud_count if isinstance(cloud_count, int) else 0
        cloud_uploading = sensor.get("cl_on") in (True, 1)

        source_links = {}
        for name in ("lan", "serial"):
            source = sources.get(name) or {}
            source_links[name] = {
                "alive": bool(source.get("alive")),
                "age_s": source.get("last_rx_age_s"),
            }
        links = {
            **source_links,
            "cloud": {
                "uploading": cloud_uploading,
                "ok_count": cloud_count,
                "last_ok_age_s": cloud_age,
                "row_ok": bool(row_ok),
            },
        }
        result = {
            "requested": requested,
            "actual": actual,
            "state": state,
            "elapsed_s": round(elapsed, 2),
            "reason": reason,
            "warning": " ".join(warnings) or None,
            "links": links,
            "serial_sent": serial_sent,
            "cloud_error": cloud_error,
            "cloud_synced": row_ok,
            "row_rev": self.row_rev,
            "mode": selected_mode or actual.get("mode") or "AUTO",
            "copy": selected_copy if selected_copy is not None else False,
            "rev": selected_rev if selected_rev is not None else 0,
            "reported": {
                "mode": actual.get("mode"),
                "copy": actual.get("copy"),
                "rev": actual.get("mrev"),
                "cloud_active": actual.get("cl_on"),
                "cloud_ok": actual.get("cl_ok"),
                "cloud_age_s": actual.get("cl_age"),
            },
            "controller_warning": " ".join(warnings) or None,
        }
        return result
