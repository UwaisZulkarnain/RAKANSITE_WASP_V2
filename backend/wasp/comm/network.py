import threading
import time

SENSOR_KEYS = ("ssid", "wst", "lap", "lapsrc", "roam", "wsw", "portal", "rssi")


def validate_ssid(ssid):
    if not isinstance(ssid, str):
        return "ssid must be text"
    if not 1 <= len(ssid.encode("utf-8")) <= 32:
        return "ssid must be 1 to 32 bytes"
    if any(c in ssid for c in "|\r\n\t") or not ssid.isprintable():
        return "ssid has characters that are not allowed"
    return None


def validate_password(password):
    if not isinstance(password, str):
        return "password must be text"
    if password == "":
        return None
    if not 8 <= len(password) <= 63:
        return "password must be 8 to 63 characters"
    if not all(32 <= ord(c) < 127 for c in password):
        return "password must use plain keyboard characters"
    return None


def build_command(action, payload):
    """Returns (serial_line, error). The password only ever lives inside the returned line."""
    payload = payload if isinstance(payload, dict) else {}
    if action == "scan":
        return "SCAN", None
    if action == "refresh":
        return "WIFI", None
    if action == "roam":
        return ("ROAM ON" if payload.get("on") else "ROAM OFF"), None
    if action == "setup":
        return ("SETUP" if payload.get("on", True) else "SETUP OFF"), None
    if action in ("add", "delete"):
        ssid = payload.get("ssid")
        ssid = ssid.strip() if isinstance(ssid, str) else ssid
        error = validate_ssid(ssid)
        if error:
            return None, error
        if action == "delete":
            return f"WIFIDEL {ssid}", None
        password = payload.get("password", "")
        error = validate_password(password)
        if error:
            return None, error
        return f"WIFIADD {ssid}|{password}", None
    return None, "unknown action"


class NetworkState:
    def __init__(self, clock=time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self._status = None
        self._status_at = None
        self._scan = None
        self._scan_at = None
        self._scan_cur = None
        self._ack = None
        self._ack_at = None
        self._event = None
        self._event_at = None

    def handle_serial(self, data):
        if not isinstance(data, dict):
            return False
        now = self._clock()
        with self._lock:
            if isinstance(data.get("wifi_status"), dict):
                self._status, self._status_at = dict(data["wifi_status"]), now
                return True
            if isinstance(data.get("scan"), list):
                self._scan, self._scan_at, self._scan_cur = list(data["scan"]), now, data.get("cur")
                return True
            if "wifi_ack" in data:
                self._ack = {k: data.get(k) for k in ("wifi_ack", "ssid", "ok", "reason")}
                self._ack_at = now
                return True
            if "wifi_event" in data:
                self._event = {k: data.get(k) for k in ("wifi_event", "why", "ssid", "ap")}
                self._event_at = now
                return True
        return False

    def snapshot(self, sensor=None, serial_alive=False):
        sensor = sensor or {}
        now = self._clock()

        def age(at):
            return None if at is None else round(now - at, 1)

        with self._lock:
            status = dict(self._status) if self._status else {}
            return {
                "live": {k: sensor.get(k) for k in SENSOR_KEYS},
                "saved": [{"ssid": s.get("ssid"), "src": s.get("src"), "rssi": s.get("rssi")}
                          for s in status.get("saved", []) if isinstance(s, dict)],
                "status": {k: v for k, v in status.items() if k != "saved"},
                "status_age_s": age(self._status_at),
                "scan": list(self._scan or []),
                "scan_age_s": age(self._scan_at),
                "scan_cur": self._scan_cur,
                "ack": self._ack,
                "ack_age_s": age(self._ack_at),
                "event": self._event,
                "event_age_s": age(self._event_at),
                "serial": bool(serial_alive),
            }


def start_status_poller(serial, interval_s=60.0):
    def loop():
        time.sleep(5)
        while True:
            serial.send("WIFI")
            time.sleep(interval_s)

    threading.Thread(target=loop, daemon=True, name="wifi-status").start()