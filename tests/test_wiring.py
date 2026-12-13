from pathlib import Path

from wasp.comm.normalize import normalize
from wasp.comm.source_manager import SensorSourceManager
from wasp.state import Store


ROOT = Path(__file__).resolve().parents[1]


def test_accepted_lan_samples_reach_store():
    store = Store()
    manager = SensorSourceManager(lambda d: store.update_sensor(normalize(d)), ROOT)
    for seq in range(1, 4):
        assert manager.submit("lan", {
            "device_id": "xiao-01",
            "boot_id": 42,
            "seq": seq,
            "temperature": 25.0 + seq,
            "humidity": 55.0,
            "gas_raw": 1200 + seq,
        })
    sensor = store.sensor()
    assert sensor["seq"] == 3
    assert sensor["age_s"] < 1


def test_serial_first_copy_keeps_lan_health_and_applies_once():
    store = Store()
    manager = SensorSourceManager(lambda d: store.update_sensor(normalize(d)), ROOT)
    sample = {
        "device_id": "xiao-01",
        "boot_id": 43,
        "seq": 2,
        "temperature": 25.0,
        "humidity": 55.0,
        "gas_raw": 1200,
    }
    assert manager.submit("serial", sample)
    assert not manager.submit("lan", sample)
    assert store.sensor()["seq"] == 2
    status = manager.status()
    assert status["sources"]["lan"]["rx_count"] == 1
    assert status["delivered_by"]["serial"] == 1
    assert status["delivered_by"]["lan"] == 0


def test_serial_sample_without_device_id_uses_configured_device():
    store = Store()
    manager = SensorSourceManager(
        lambda d: store.update_sensor(normalize(d)), ROOT, device_id="xiao-01"
    )
    assert manager.submit("serial", {
        "boot_id": 44,
        "seq": 1,
        "temperature": 26.0,
        "humidity": 56.0,
        "gas_raw": 1201,
    })
    sensor = store.sensor()
    assert sensor["device_id"] == "xiao-01"
    assert sensor["seq"] == 1
