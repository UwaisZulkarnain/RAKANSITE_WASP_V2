from types import SimpleNamespace

from wasp.comm.beacon import beacon_payload, broadcast_targets
from wasp.comm.network import NetworkState, build_command, validate_password, validate_ssid
from wasp.comm.normalize import normalize
from wasp.comm.serial_reader import SerialReader
from wasp.config import Thresholds
from wasp.state import Store
from wasp.web.app import AppContext, create_app


def test_validators():
    assert validate_ssid("TestHotspot") is None
    assert validate_ssid("") and validate_ssid("a" * 33) and validate_ssid("bad|name") and validate_ssid(None)
    assert validate_password("") is None and validate_password("12345678") is None
    assert validate_password("short") and validate_password("x" * 64) and validate_password("pässwörd12")


def test_build_command():
    assert build_command("add", {"ssid": " Bon ", "password": "secret123"}) == ("WIFIADD Bon|secret123", None)
    assert build_command("add", {"ssid": "Bon", "password": "short"})[0] is None
    assert build_command("delete", {"ssid": "Bon"}) == ("WIFIDEL Bon", None)
    assert build_command("roam", {"on": False}) == ("ROAM OFF", None)
    assert build_command("roam", {"on": True}) == ("ROAM ON", None)
    assert build_command("setup", {"on": True}) == ("SETUP", None)
    assert build_command("setup", {"on": False}) == ("SETUP OFF", None)
    assert build_command("scan", {}) == ("SCAN", None)
    assert build_command("refresh", {}) == ("WIFI", None)
    assert build_command("nope", {})[0] is None


def test_network_state_consumes_only_wifi_lines():
    ns = NetworkState(clock=lambda: 100.0)
    assert ns.handle_serial({"wifi_status": {"state": "connected", "saved": [{"ssid": "A", "src": "fw", "rssi": -60}]}})
    assert ns.handle_serial({"scan": [{"ssid": "A", "rssi": -60, "enc": True, "known": True}], "cur": "A"})
    assert ns.handle_serial({"wifi_ack": "add", "ssid": "B", "ok": True, "reason": "added"})
    assert ns.handle_serial({"wifi_event": "portal_open", "why": "no saved network in range", "ssid": "", "ap": "WASP-SETUP-1A2B"})
    assert not ns.handle_serial({"boot_id": 1, "seq": 2, "temperature": 25.0})
    snap = ns.snapshot({"ssid": "A", "wst": "connected", "rssi": -60, "lapsrc": "beacon"}, serial_alive=True)
    assert snap["live"]["ssid"] == "A" and snap["saved"][0] == {"ssid": "A", "src": "fw", "rssi": -60}
    assert snap["scan_cur"] == "A" and snap["ack"]["reason"] == "added" and snap["event"]["wifi_event"] == "portal_open"
    assert snap["serial"] is True and "password" not in str(snap).lower()


def test_beacon_payload_and_targets():
    assert beacon_payload(5000, "xiao-01") == b"WASP1 5000 xiao-01"
    assert "255.255.255.255" in broadcast_targets()


def test_normalize_passes_wifi_fields():
    out = normalize({"boot_id": 1, "seq": 1, "ssid": "A", "wst": "connected", "lap": "172.20.10.2",
                     "lapsrc": "beacon", "roam": 1, "wsw": 0, "portal": 0})
    for key in ("ssid", "wst", "lap", "lapsrc", "roam", "wsw", "portal"):
        assert key in out


def test_send_raw_keeps_case_and_rejects_newlines():
    class FakePort:
        is_open = True

        def __init__(self):
            self.data = b""

        def write(self, chunk):
            self.data += chunk

        def flush(self):
            pass

    reader = SerialReader(cfg=None, manager=None)
    reader.handle = FakePort()
    assert reader.send_raw("WIFIADD Bon|MixedCase1")
    assert reader.handle.data == b"WIFIADD Bon|MixedCase1\n"
    assert not reader.send_raw("WIFI\nSCAN")
    assert reader.send("status") and reader.handle.data.endswith(b"STATUS\n")


def test_wifi_route_validates_password_without_echoing_it():
    class Manager:
        def status(self):
            return {"sources": {"serial": {"alive": False}}}

    class Serial:
        def send_raw(self, line):
            raise AssertionError("invalid command must not be sent")

    cfg = SimpleNamespace(live_jpeg_quality=80, live_max_fps=30)
    ctx = AppContext(cfg, Store(), None, Manager(), Serial(), None, network=NetworkState())
    client = create_app(ctx).test_client()
    response = client.post("/api/wifi", json={"action": "add", "ssid": "x", "password": "short"})
    assert response.status_code == 400
    assert "short" not in response.get_data(as_text=True)


def test_api_state_includes_network_key():
    class Manager:
        def status(self):
            return {"sources": {"serial": {"alive": False}}}

    class Mode:
        def status(self, sensor, comm):
            return {}

    class Database:
        def recent_alerts(self, count, today_only=True):
            return []

    class FakeStore:
        def sensor(self):
            return {}

        def cv(self):
            return {"classes": [], "persons": [], "online": False}

        def decision(self):
            return None

        def last_spoken(self):
            return None

    cfg = SimpleNamespace(
        live_jpeg_quality=80, live_max_fps=30, th=Thresholds(32.8, 39.4, 46.1, 2250, 3000, 80.0, 10.0),
        cloud_enabled=False,
    )
    ctx = AppContext(cfg, FakeStore(), Database(), Manager(), object(), Mode(), network=NetworkState())
    response = create_app(ctx).test_client().get("/api/state")
    assert response.status_code == 200
    assert "network" in response.get_json()

