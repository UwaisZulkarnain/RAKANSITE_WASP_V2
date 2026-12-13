from types import SimpleNamespace

from wasp.config import Thresholds
from wasp.decision.engine import DecisionEngine


class FakeStore:
    def __init__(self, sensor, cv):
        self._sensor = sensor
        self._cv = cv
        self._decision = None
        self._spoken = None
    def sensor(self):
        return dict(self._sensor)
    def cv(self):
        return dict(self._cv)
    def set_decision(self, value):
        self._decision = value
    def set_last_spoken(self, key, text):
        self._spoken = (key, text)
    def decision(self):
        return self._decision


class FakeDb:
    def __init__(self):
        self.alerts = []
        self.decisions = []
    def log_alert(self, kind, details):
        self.alerts.append((kind, details))
    def log_decision(self, a):
        self.decisions.append(a)


class FakeTts:
    def __init__(self):
        self.texts = []
    def say(self, text):
        self.texts.append(text)


class FakeNotifier:
    def __init__(self):
        self.items = []
    def supervisor(self, a):
        self.items.append(a)


class FakeNode:
    def __init__(self):
        self.commands = []
    def send(self, cmd):
        self.commands.append(cmd)


def make_engine(sensor, cv=None):
    cfg = SimpleNamespace(
        decision_hz=2.0, event_hold_s=1.0, tts_cooldown_s=15.0,
        medium_cooldown_s=60.0, high_cooldown_s=30.0, low_log_every_s=60.0,
        heat_window_s=60.0, clear_delay_s=10.0,
        th=Thresholds(32.8, 39.4, 46.1, 2250, 3000, 80.0, 10.0),
    )
    store = FakeStore({**sensor, "age_s": 0.0}, cv or {"online": False, "persons": []})
    db, tts, notifier, node = FakeDb(), FakeTts(), FakeNotifier(), FakeNode()
    engine = DecisionEngine(cfg, store, db, tts, notifier, node)
    return engine, store, db, tts, notifier, node


def high_sensor():
    return {"temperature": 35, "humidity": 60, "gas_raw": 1150}


def test_high_hold_and_repeat():
    engine, _, db, tts, _, _ = make_engine(high_sensor())
    engine.tick(0.0)
    assert not tts.texts and not db.alerts
    engine.tick(1.1)
    assert len(db.alerts) == 1 and db.alerts[0][0] == "RISK_HIGH"
    assert len(tts.texts) == 1
    engine.tick(20.0)
    assert len(db.alerts) == 1
    engine.tick(31.1)
    assert len(db.alerts) == 2
    engine.tick(46.2)
    assert len(tts.texts) == 3


def test_signature_change_and_low_clear():
    engine, store, db, _, _, _ = make_engine(high_sensor())
    engine.tick(0.0); engine.tick(1.1)
    store._cv = {"online": True, "persons": [{"missing": ["helmet", "vest"], "present": [], "vest_unverified": False}]}
    engine.tick(2.2); engine.tick(3.3)
    assert any(kind == "RISK_CRITICAL" for kind, _ in db.alerts)
    store._sensor = {"temperature": 25, "humidity": 57, "gas_raw": 1150, "age_s": 0.0}
    store._cv = {"online": False, "persons": []}
    engine.tick(4.4); engine.tick(14.5)
    assert sum(kind == "RISK_CLEARED" for kind, _ in db.alerts) == 1


def test_tier_actions_and_stale():
    engine, _, db, _, notifier, node = make_engine(high_sensor())
    engine.tick(0.0); engine.tick(1.1)
    assert not node.commands
    # Critical PPE case exercises tier 4 and tier 3 notification
    critical = make_engine(
        {"temperature": 35, "humidity": 60, "gas_raw": 3100},
        {"online": True, "persons": [{"missing": ["helmet"], "present": [], "vest_unverified": False}]},
    )
    ce, cs, cdb, _, cn, cnode = critical
    ce.tick(0.0); ce.tick(1.1)
    assert cnode.commands == ["ALERT"]
    assert cn.items
    stale_engine, _, stale_db, stale_tts, _, _ = make_engine({"temperature": 35, "humidity": 60, "gas_raw": 3100})
    stale_engine.store._sensor["age_s"] = 20.0
    stale_engine.tick(0.0); stale_engine.tick(1.1)
    assert not stale_tts.texts


def test_heat_window_requires_sustained_samples():
    engine, store, _, _, _, _ = make_engine(
        {"temperature": 28, "humidity": 64, "gas_raw": 1150, "seq": 0}
    )
    for seq in range(1, 30):
        store._sensor.update(temperature=28, humidity=64, seq=seq)
        decision = engine.tick((seq - 1) * 2.0)
    store._sensor.update(temperature=36, humidity=91, seq=30)
    decision = engine.tick(58.0)
    assert decision.risk == "LOW"

    for seq in range(31, 60):
        store._sensor.update(temperature=36, humidity=91, seq=seq)
        decision = engine.tick((seq - 1) * 2.0)
    assert decision.risk == "CRITICAL"


def test_clear_delay_keeps_medium_stable_for_ten_seconds():
    engine, store, db, _, _, _ = make_engine(
        {"temperature": 25, "humidity": 57, "gas_raw": 2500}
    )
    engine.tick(0.0)
    engine.tick(1.1)
    store._sensor["gas_raw"] = 1150
    engine.tick(2.0)
    engine.tick(7.0)
    decision = store.decision()
    assert decision["risk"] == "MEDIUM"
    assert 4.9 <= decision["clear_in_s"] <= 5.1
    engine.tick(12.1)
    assert store.decision()["risk"] == "LOW"
    assert sum(kind == "RISK_CLEARED" for kind, _ in db.alerts) == 1


def test_medium_low_flapping_does_not_clear_or_repeat():
    engine, store, db, _, _, _ = make_engine(
        {"temperature": 25, "humidity": 57, "gas_raw": 2500}
    )
    engine.tick(0.0)
    for now in range(2, 32, 2):
        store._sensor["gas_raw"] = 1150 if now % 4 == 2 else 2500
        engine.tick(float(now))
    assert sum(kind == "RISK_MEDIUM" for kind, _ in db.alerts) == 1
    assert sum(kind == "RISK_CLEARED" for kind, _ in db.alerts) == 0
