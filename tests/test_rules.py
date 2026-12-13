from wasp.config import Thresholds
from wasp.decision.rules import evaluate, heat_index_c


def th():
    return Thresholds(32.8, 39.4, 46.1, 2250, 3000, 80.0, 10.0)


def test_heat_index():
    assert 34 <= heat_index_c(30, 70) <= 36
    assert 44 <= heat_index_c(35, 60) <= 47
    assert heat_index_c(25, 57) < 27
    assert heat_index_c(None, 50) is None
    assert heat_index_c(30, None) == 30


def test_normal_and_gas():
    sensor = {"temperature": 25.4, "humidity": 57, "gas_raw": 1150}
    a = evaluate(sensor, {"online": False, "persons": []}, th())
    assert a.risk == "LOW" and a.tts_key is None
    assert "camera offline" in a.vision.message.lower()
    a = evaluate({**sensor, "gas_raw": 2500}, {"online": False, "persons": []}, th())
    assert a.risk == "MEDIUM"
    a = evaluate({**sensor, "gas_raw": 3100}, {"online": False, "persons": []}, th())
    assert a.risk == "HIGH" and a.tts_key == "TTS_ENV_GAS_HIGH"


def test_heat_bands():
    moderate = evaluate({"temperature": 30, "humidity": 70, "gas_raw": 1150}, {"online": False}, th())
    assert moderate.risk == "MEDIUM"
    humid = evaluate({"temperature": 30, "humidity": 85, "gas_raw": 1150}, {"online": False}, th())
    assert humid.tts_key == "TTS_ENV_HUMID_HIGH"
    high = evaluate({"temperature": 35, "humidity": 60, "gas_raw": 1150}, {"online": False}, th())
    assert high.risk == "HIGH" and high.tts_key == "TTS_ENV_HEAT_HIGH"
    critical = evaluate({"temperature": 35, "humidity": 60, "gas_raw": 3100}, {"online": False}, th())
    assert critical.risk == "CRITICAL" and critical.tts_key == "TTS_ENV_HEAT_GAS"
    very_high = evaluate({"temperature": 40, "humidity": 60, "gas_raw": 1150}, {"online": False}, th())
    assert very_high.risk == "CRITICAL"


def test_smoothed_heat_ignores_single_breath_spike():
    sensor = {"temperature": 36, "humidity": 91, "gas_raw": 1150}
    ignored = evaluate(sensor, {"online": False}, th(), heat_temp=28, heat_hum=64)
    assert ignored.risk == "LOW"
    assert "60 s avg" in ignored.environment.facts[2]
    sustained = evaluate(sensor, {"online": False}, th(), heat_temp=36, heat_hum=91)
    assert sustained.risk == "CRITICAL"


def test_active_hazards_use_deadband():
    gas_high = evaluate(
        {"temperature": 25, "humidity": 57, "gas_raw": 2950},
        {"online": False}, th(), active_keys={"gas_high"},
    )
    assert gas_high.environment.risk == "HIGH"
    assert "gas_high" in gas_high.keys

    gas_medium = evaluate(
        {"temperature": 25, "humidity": 57, "gas_raw": 2850},
        {"online": False}, th(), active_keys={"gas_high"},
    )
    assert gas_medium.environment.risk == "MEDIUM"
    assert "gas_med" in gas_medium.keys

    hi = heat_index_c(32.2, 64)
    assert 38.4 <= hi < 39.4
    heat_high = evaluate(
        {"temperature": 32.2, "humidity": 64, "gas_raw": 1150},
        {"online": False}, th(), active_keys={"heat2"},
    )
    assert heat_high.heat_index_c == hi
    assert heat_high.environment.risk == "HIGH"
    assert "heat2" in heat_high.keys


def test_ppe():
    cv = {"online": True, "persons": [{"missing": ["helmet"], "present": [], "vest_unverified": False}]}
    a = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150}, cv, th())
    assert a.risk == "HIGH" and a.tts_key == "TTS_HIGH_Helmet"
    cv_both = {"online": True, "persons": [{"missing": ["helmet", "vest"], "present": [], "vest_unverified": False}]}
    a = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150}, cv_both, th())
    assert a.tts_key == "TTS_HIGH_Helmet_Harness"
    assert a.tts_text == "Perhatian! Helmet dan Harness tidak dipakai. Sila pakai sekarang!"
    gas = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 3100}, cv, th())
    assert gas.risk == "CRITICAL"
    goggles = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150},
                       {"online": True, "persons": [{"missing": ["goggles"], "present": [], "vest_unverified": False}]}, th())
    assert goggles.risk == "MEDIUM"
    unverified = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150},
                          {"online": True, "persons": [{"missing": [], "present": ["helmet"], "vest_unverified": True}]}, th())
    assert unverified.risk == "MEDIUM"


def test_edge_cases():
    cv = {"online": False, "persons": [{"missing": [], "present": ["helmet"]}]}
    a = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150}, cv, th())
    assert a.risk == "LOW" and "camera offline" in a.vision.message.lower()
    stale = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 3100}, {"online": False}, th(), sensor_stale=True)
    assert stale.risk == "LOW" and stale.environment.risk == "LOW" and stale.tts_key is None
    empty = evaluate({"temperature": None, "humidity": None, "gas_raw": None}, {"online": False}, th())
    assert empty.risk == "LOW"
    first = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150}, {"online": False}, th())
    same = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 1150}, {"online": False}, th())
    changed = evaluate({"temperature": 25, "humidity": 57, "gas_raw": 2500}, {"online": False}, th())
    assert first.signature == same.signature
    assert first.signature != changed.signature
