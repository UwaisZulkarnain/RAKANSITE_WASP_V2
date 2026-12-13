import pytest

from wasp.comm.mode_controller import ModeController
from wasp.comm.normalize import normalize
from wasp.state import Store
from wasp.web.app import AppContext, create_app


class FakeResponse:
    def __init__(self, value=None, status_code=200):
        self.value = value
        self.status_code = status_code

    def json(self):
        return self.value

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP {}".format(self.status_code))


class FakeSession:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.posts = []

    def get(self, *args, **kwargs):
        return FakeResponse(self.rows)

    def post(self, *args, **kwargs):
        self.posts.append(kwargs)
        return FakeResponse([], status_code=201)


class FakeSerial:
    def __init__(self):
        self.commands = []

    def send(self, command):
        self.commands.append(command)
        return True


class FakeManager:
    def __init__(self, cloud_enabled=False, supabase_key="", rows=None):
        self.cloud_enabled = cloud_enabled
        self.supabase_key = supabase_key
        self.supabase_url = "https://example.invalid"
        self.session = FakeSession(rows)

    def auth_headers(self):
        return {"apikey": self.supabase_key}

    def submit(self, source, sample):
        return True

    def status(self):
        return {
            "active_tier": None,
            "sources": {
                name: {"alive": False, "last_rx_age_s": None}
                for name in ("lan", "serial", "cloud")
            },
        }


class FakeConfig:
    ingest_token = ""


class FakeDatabase:
    pass


class FakeClock:
    def __init__(self, wall=1_765_000_100, monotonic=0.0):
        self.wall = wall
        self.monotonic_value = monotonic

    def time(self):
        return self.wall

    def monotonic(self):
        return self.monotonic_value

    def advance(self, seconds):
        self.wall += seconds
        self.monotonic_value += seconds


def make_controller(manager=None, clock=None):
    manager = manager or FakeManager()
    clock = clock or FakeClock()
    serial = FakeSerial()
    controller = ModeController(
        "xiao-01",
        manager,
        serial,
        cloud_sync_enabled=True,
        clock=clock.time,
        monotonic=clock.monotonic,
    )
    return controller, serial, clock, manager


def matching_sample(request, **overrides):
    sample = {
        "mode": request["mode"],
        "copy": request["copy"],
        "mrev": request["rev"],
    }
    sample.update(overrides)
    return sample


def test_revisions_increase_and_exceed_startup_row_revision():
    manager = FakeManager(
        cloud_enabled=True,
        supabase_key="sb_secret_test",
        rows=[{"mode": "AUTO", "copy": False, "rev": 250}],
    )
    controller, serial, _, _ = make_controller(manager)

    first = controller.set_mode("LAN", False, channels=[])
    second = controller.set_mode("AUTO", True, channels=[])

    assert first["requested"]["rev"] == 251
    assert second["requested"]["rev"] == 252
    assert serial.commands == []

def test_startup_row_only_seeds_revision():
    manager = FakeManager(
        cloud_enabled=True,
        supabase_key="sb_secret_test",
        rows=[{"mode": "CLOUD", "copy": True, "rev": 17}],
    )
    controller, _, _, _ = make_controller(manager)

    state = controller.status()

    assert state["requested"] is None
    assert state["state"] == "idle"
    assert state["actual"] == {"mode": None, "copy": None, "mrev": None}
    assert state["row_rev"] == 17


def test_revision_uses_time_floor_when_row_revision_is_older():
    controller, _, _, _ = make_controller()

    result = controller.set_mode("LAN", False, channels=[])

    assert result["requested"]["rev"] == 100


def test_matching_sample_moves_applying_to_ok():
    controller, _, _, _ = make_controller()
    result = controller.set_mode("LAN", False, channels=[])

    state = controller.status(matching_sample(result["requested"]))

    assert state["state"] == "ok"
    assert state["actual"]["mode"] == "LAN"


def test_lower_device_revision_remains_applying():
    controller, _, _, _ = make_controller()
    result = controller.set_mode("LAN", False, channels=[])

    state = controller.status(matching_sample(
        result["requested"], mrev=result["requested"]["rev"] - 1
    ))

    assert state["state"] == "applying"


@pytest.mark.parametrize("mode", ["CLOUD", "SERIAL"])
def test_copy_is_ignored_when_matching_cloud_or_serial(mode):
    controller, _, _, _ = make_controller()
    result = controller.set_mode(mode, True, channels=[])

    state = controller.status(matching_sample(
        result["requested"], copy=False
    ))

    assert state["state"] == "ok"


def test_request_fails_after_twelve_seconds():
    controller, _, clock, _ = make_controller()
    controller.set_mode("LAN", False, channels=[])

    clock.advance(12)
    controller.tick()
    state = controller.status()

    assert state["state"] == "failed"
    assert state["elapsed_s"] == 12
    assert state["reason"] == "No matching device sample before timeout"


def test_row_upsert_runs_for_cloud_request_but_not_lan_without_cloud_actual():
    manager = FakeManager(
        cloud_enabled=True,
        supabase_key="sb_secret_test",
        rows=[{"mode": "AUTO", "copy": False, "rev": 3}],
    )
    controller, _, _, _ = make_controller(manager)

    controller.set_mode("CLOUD", False, channels=["row"])
    assert len(manager.session.posts) == 1
    assert manager.session.posts[0]["json"]["updated_at"]
    controller.set_mode("LAN", False, channels=["row"])
    assert len(manager.session.posts) == 1


def test_row_is_retried_for_auto_when_device_reports_cloud():
    manager = FakeManager(
        cloud_enabled=True,
        supabase_key="sb_secret_test",
        rows=[{"mode": "CLOUD", "copy": False, "rev": 9}],
    )
    controller, serial, clock, _ = make_controller(manager)
    controller.observe_sample({"mode": "CLOUD", "copy": False, "mrev": 9})
    controller.set_mode("AUTO", False, channels=["row"])

    clock.advance(2)
    controller.tick()

    assert len(manager.session.posts) == 2
    assert manager.session.posts[-1]["json"]["mode"] == "AUTO"
    assert serial.commands == []


def test_ingest_response_contains_latest_command():
    manager = FakeManager()
    controller, serial, _, _ = make_controller(manager)
    controller.set_mode("CLOUD", True, channels=[])
    app = create_app(AppContext(
        FakeConfig(), Store(), FakeDatabase(), manager, serial, controller
    ))

    response = app.test_client().post("/ingest", json=[{"seq": 1}])

    assert response.status_code == 200
    assert response.get_json()["cmd"] == {
        "mode": "CLOUD", "copy": True, "rev": 100
    }


def test_invalid_mode_raises_value_error():
    controller, serial, _, _ = make_controller()

    with pytest.raises(ValueError):
        controller.set_mode("INVALID", False)

    assert serial.commands == []


def test_channels_subset_is_respected_and_validated():
    manager = FakeManager(
        cloud_enabled=True,
        supabase_key="sb_secret_test",
        rows=[{"mode": "CLOUD", "copy": False, "rev": 3}],
    )
    controller, serial, _, _ = make_controller(manager)
    controller.observe_sample({"mode": "CLOUD", "copy": False, "mrev": 3})

    controller.set_mode("AUTO", False, channels=["row"])
    assert serial.commands == []
    assert len(manager.session.posts) == 1
    with pytest.raises(ValueError):
        controller.set_mode("AUTO", False, channels=["mqtt"])


def test_mode_route_is_localhost_only_and_accepts_channels_for_tests():
    manager = FakeManager()
    controller, serial, _, _ = make_controller(manager)
    app = create_app(AppContext(
        FakeConfig(), Store(), FakeDatabase(), manager, serial, controller
    ))
    client = app.test_client()

    denied = client.post(
        "/api/mode",
        json={"mode": "AUTO", "copy": False},
        environ_overrides={"REMOTE_ADDR": "192.0.2.1"},
    )
    accepted = client.post(
        "/api/mode",
        json={"mode": "SERIAL", "copy": False, "channels": ["serial"]},
    )

    assert denied.status_code == 403
    assert accepted.status_code == 200
    assert accepted.get_json()["requested"]["mode"] == "SERIAL"


def test_mode_state_exposes_required_shape():
    controller, _, _, _ = make_controller()

    state = controller.status()

    assert {
        "requested", "actual", "state", "elapsed_s", "reason", "warning", "links"
    }.issubset(state)
    assert set(state["links"]) == {"lan", "serial", "cloud"}
    assert set(state["links"]["cloud"]) == {
        "uploading", "ok_count", "last_ok_age_s", "row_ok"
    }


def test_normalize_preserves_firmware_mode_telemetry():
    normalized = normalize({
        "mode": "LAN",
        "copy": 1,
        "mrev": 4,
        "cl_on": 0,
        "cl_ok": 12,
        "cl_age": 3.5,
    })

    assert {key: normalized[key] for key in ("mode", "copy", "mrev", "cl_on", "cl_ok", "cl_age")} == {
        "mode": "LAN",
        "copy": 1,
        "mrev": 4,
        "cl_on": 0,
        "cl_ok": 12,
        "cl_age": 3.5,
    }
