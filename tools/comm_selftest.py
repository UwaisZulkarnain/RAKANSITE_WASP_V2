import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from wasp.comm.source_manager import PRIORITY, SensorSourceManager


def sample(seq, boot_id=100, device_id="xiao-01"):
    return {
        "device_id": device_id,
        "boot_id": boot_id,
        "seq": seq,
        "temperature": 25.0,
        "humidity": 55.0,
        "gas_raw": 1200,
        "gas_mv": 1000,
        "motion": 0,
        "alert": 0,
    }


def manager():
    applied = []
    mgr = SensorSourceManager(lambda data: applied.append(data), ROOT)
    return mgr, applied


def run():
    tests = []

    def test(name, fn):
        try:
            fn()
            print("PASS {}".format(name))
            tests.append(True)
        except Exception as exc:
            print("FAIL {}: {}".format(name, exc))
            tests.append(False)

    def increasing_sequence():
        mgr, applied = manager()
        assert all(mgr.submit("serial", sample(seq)) for seq in (1, 2, 3))
        assert [item["seq"] for item in applied] == [1, 2, 3]
        assert mgr.status()["delivered_by"]["serial"] == 3
    test("one source increasing sequence", increasing_sequence)

    def first_copy_wins():
        mgr, applied = manager()
        assert mgr.submit("serial", sample(1))
        assert not mgr.submit("lan", sample(1))
        status = mgr.status()
        assert len(applied) == 1
        assert status["delivered_by"]["serial"] == 1
        assert status["dedup_dropped"] == 1
        assert status["sources"]["serial"]["alive"]
        assert status["sources"]["lan"]["alive"]
        assert status["last_applied_source"] == "serial"
    test("same sequence serial then LAN applies once", first_copy_wins)

    def older_sequence():
        mgr, applied = manager()
        assert mgr.submit("serial", sample(5))
        assert not mgr.submit("serial", sample(4))
        assert [item["seq"] for item in applied] == [5]
    test("older sequence dropped", older_sequence)

    def new_boot_and_old_boot():
        mgr, applied = manager()
        assert mgr.submit("serial", sample(5, 100))
        assert mgr.submit("serial", sample(1, 101))
        assert not mgr.submit("serial", sample(99, 100))
        assert [(item["boot_id"], item["seq"]) for item in applied] == [(100, 5), (101, 1)]
    test("new boot accepted and old boot dropped", new_boot_and_old_boot)

    def lan_only():
        mgr, applied = manager()
        assert all(mgr.submit("lan", sample(seq)) for seq in (1, 2, 3))
        status = mgr.status()
        assert [item["seq"] for item in applied] == [1, 2, 3]
        assert status["delivered_by"]["lan"] == 3
        assert status["active_tier"] == "lan"
    test("LAN only applies all samples", lan_only)

    def simultaneous_serial_first():
        mgr, applied = manager()
        for seq in (1, 2, 3):
            assert mgr.submit("serial", sample(seq))
            assert not mgr.submit("lan", sample(seq))
        status = mgr.status()
        assert [item["seq"] for item in applied] == [1, 2, 3]
        assert status["active_tier"] == "lan"
        assert status["delivered_by"]["serial"] == 3
        assert status["delivered_by"]["lan"] == 0
    test("serial first while LAN live applies each once", simultaneous_serial_first)

    def lan_stops_serial_continues():
        mgr, applied = manager()
        assert mgr.submit("lan", sample(1))
        assert not mgr.submit("serial", sample(1))
        time.sleep(4.1)
        assert mgr.status()["active_tier"] == "serial"
        assert mgr.submit("serial", sample(2))
        time.sleep(0.1)
        assert mgr.submit("serial", sample(3))
        assert [item["seq"] for item in applied] == [1, 2, 3]
        assert mgr.status()["active_tier"] == "serial"
    test("LAN expires while serial delivery continues", lan_stops_serial_continues)

    def lan_returns():
        mgr, _ = manager()
        assert mgr.submit("serial", sample(1))
        time.sleep(4.1)
        assert mgr.status()["active_tier"] == "serial"
        assert mgr.submit("lan", sample(2))
        assert mgr.status()["active_tier"] == "lan"
    test("LAN return takes display priority immediately", lan_returns)

    def cloud_backfill():
        mgr, applied = manager()
        assert mgr.submit("serial", sample(1))
        assert mgr.submit("serial", sample(2))
        assert not mgr.submit("cloud", sample(1))
        assert not mgr.submit("cloud", sample(2))
        status = mgr.status()
        assert [item["seq"] for item in applied] == [1, 2]
        assert status["dedup_dropped"] == 2
    test("cloud backfill duplicates dropped", cloud_backfill)

    def all_silent():
        mgr, _ = manager()
        assert mgr.submit("cloud", sample(1))
        time.sleep(10.1)
        assert mgr.status()["active_tier"] is None
    test("all links silent reports no active tier", all_silent)

    assert PRIORITY == ("lan", "cloud", "serial")
    print("SUMMARY {}/{} PASS".format(sum(tests), len(tests)))
    return 0 if all(tests) else 1


if __name__ == "__main__":
    raise SystemExit(run())
