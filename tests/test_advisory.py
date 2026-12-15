from types import SimpleNamespace

from wasp.comm.normalize import normalize
from wasp.config import Thresholds
from wasp.decision.advisory import Advisory, eta_minutes, forecast_warning
from wasp.ml_log import COLUMNS, MlLogger

TH = Thresholds(32.8, 39.4, 46.1, 2250, 3000, 80.0, 10.0)


class FakeStore:
    def __init__(self):
        self.s = {}

    def sensor(self):
        return dict(self.s)

    def cv(self):
        return {"online": True, "persons": [{"items": {"helmet": "missing", "vest": "worn"}}]}

    def decision(self):
        return {"risk": "HIGH"}


class FakeDb:
    def __init__(self):
        self.rows = []

    def log_alert(self, kind, details):
        self.rows.append((kind, details))


class FakeSerial:
    def __init__(self):
        self.sent = []

    def send(self, cmd):
        self.sent.append(cmd)
        return True


def sample(seq, **kw):
    base = {"boot_id": 1, "seq": seq, "age_s": 1.0, "ml": 1, "anom": 3.0, "anf": 0, "temperature": 33.0,
            "humidity": 55.0, "gas_raw": 1300, "hi5": 37.9, "g5": 1305, "sim": 0}
    return {**base, **kw}


def test_eta_only_when_rising_towards_the_limit_soon():
    assert eta_minutes(38.0, 39.8, 39.4) == 3.9
    assert eta_minutes(40.0, 41.0, 39.4) is None
    assert eta_minutes(38.0, 37.5, 39.4) is None
    assert eta_minutes(30.0, 30.5, 39.4) is None
    assert forecast_warning(2000, 2400, [("HIGH", 3000), ("MEDIUM", 2250)])["level"] == "MEDIUM"


def test_forecast_needs_two_samples_and_logs_once():
    store, db = FakeStore(), FakeDb()
    adv = Advisory(store, db, TH)
    store.s = sample(1, gas_raw=2100, g5=2400)
    assert adv.update(store.sensor())["gas"]["warn"] is None
    for seq in range(2, 8):
        store.s = sample(seq, gas_raw=2100 + seq, g5=2400)
        result = adv.update(store.sensor())
    assert result["gas"]["warn"]["level"] == "MEDIUM"
    assert db.rows == []
    for seq in range(8, 12):
        store.s = sample(seq, gas_raw=2900, g5=3100)
        adv.update(store.sensor())
    assert [r[0] for r in db.rows] == ["ML_FORECAST"]
    assert "Gas forecast: HIGH" in db.rows[0][1]


def test_anomaly_edge_logged_once_with_sim_prefix():
    store, db = FakeStore(), FakeDb()
    adv = Advisory(store, db, TH)
    for seq in range(1, 6):
        store.s = sample(seq, anf=1, anom=900.0, sim=1, simt=11 * 3600 + 25 * 60)
        result = adv.update(store.sensor())
    assert result["anomaly"]["active"] and result["sim_time"] == "11:25"
    assert db.rows == [("ML_ANOMALY", "[SIM] Unusual sensor pattern, check the area (score 900)")]


def test_stale_or_warming_up_is_not_ready():
    adv = Advisory(FakeStore(), FakeDb(), TH)
    assert adv.update(sample(1, age_s=30.0))["ready"] is False
    assert adv.update(sample(2, ml=0))["ready"] is False


def test_sim_request_is_sent_and_resent_until_the_node_follows():
    t = [0.0]
    store, serial = FakeStore(), FakeSerial()
    adv = Advisory(store, FakeDb(), TH, serial, clock=lambda: t[0])
    adv.set_sim(True)
    store.s = sample(1, sim=0)
    adv.tick()
    t[0] = 6.0
    adv.tick()
    store.s = sample(2, sim=1)
    t[0] = 20.0
    adv.tick()
    assert serial.sent == ["SIM ON", "SIM ON"]
    assert adv.current()["sim_requested"] is True


def test_normalize_keeps_ml_fields():
    out = normalize({"temperature": 30.0, "ml": 1, "anom": 12.5, "anf": 0, "hi5": 35.1, "g5": 1400, "sim": 1, "simt": 40000})
    assert {k: out[k] for k in ("ml", "anom", "anf", "hi5", "g5", "sim", "simt")} == {
        "ml": 1, "anom": 12.5, "anf": 0, "hi5": 35.1, "g5": 1400, "sim": 1, "simt": 40000}


def test_ml_logger_writes_each_new_sample_once(tmp_path):
    store = FakeStore()
    logger = MlLogger(store, tmp_path, clock=lambda: 1_700_000_000.0)
    store.s = sample(1)
    assert logger.tick() is True
    assert logger.tick() is False
    store.s = sample(2)
    assert logger.tick() is True
    lines = logger.path_for(1_700_000_000.0).read_text(encoding="utf-8").splitlines()
    assert lines[0].split(",") == COLUMNS
    assert len(lines) == 3
    row = dict(zip(COLUMNS, lines[1].split(",")))
    assert row["risk"] == "HIGH" and row["persons"] == "1" and row["helmet_missing"] == "1"


def test_api_sim_and_ingest_reply(monkeypatch):
    from wasp.web.app import AppContext, create_app

    store = FakeStore()
    store.s = sample(1)
    adv = Advisory(store, FakeDb(), TH, FakeSerial())

    class Manager:
        def submit(self, source, row):
            return True

    class Mode:
        def lan_response(self):
            return {"cmd": {"mode": "AUTO", "copy": False, "rev": 0}, "mode": "AUTO", "copy": False, "rev": 0}

    cfg = SimpleNamespace(live_jpeg_quality=80, live_max_fps=30, th=TH, cloud_enabled=False, ingest_token="")
    ctx = AppContext(cfg, store, FakeDb(), Manager(), FakeSerial(), Mode(), advisory=adv)
    client = create_app(ctx).test_client()
    assert client.post("/ingest", json=[{"seq": 1}]).get_json()["sim"] == 0
    assert client.post("/api/sim", json={"on": True}).get_json() == {"requested": True, "actual": False}
    assert client.post("/ingest", json=[{"seq": 2}]).get_json()["sim"] == 1


def test_status_and_warm_up_countdown():
    adv = Advisory(FakeStore(), FakeDb(), TH)
    warming = adv.update(sample(1, ml=0, uptime_s=200))
    assert warming["status"] == "warming" and warming["warm_s"] == 230
    assert adv.update(sample(2))["status"] == "ready"
    assert adv.update(sample(3, age_s=60.0))["status"] == "offline"


def test_lead_time_when_a_forecast_comes_true():
    t = [1000.0]
    store = FakeStore()
    adv = Advisory(store, FakeDb(), TH, clock=lambda: t[0])
    for seq in range(1, 4):
        t[0] += 2
        adv.update(sample(seq, gas_raw=2100, g5=2400))
    t[0] += 240
    adv.update(sample(10, gas_raw=2300, g5=2500))
    lead = adv.current()["lead"]
    assert lead["what"] == "gas" and lead["level"] == "MEDIUM" and 4.0 <= lead["lead_min"] <= 4.2
    assert adv.current()["today"]["leads"] == 1


def test_anomaly_limit_is_read_from_the_model_header(tmp_path):
    from wasp.decision.advisory import read_threshold

    header = tmp_path / "wasp_ml_model.h"
    header.write_text("static const float WASP_ANOM_THRESHOLD = 706.312f;\n", encoding="utf-8")
    assert read_threshold(header) == 706.312
    assert read_threshold(tmp_path / "missing.h") is None
    assert Advisory(FakeStore(), FakeDb(), TH).threshold is not None
