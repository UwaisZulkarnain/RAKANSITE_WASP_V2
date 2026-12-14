import os
import sqlite3
import time
from datetime import datetime

import numpy as np

from wasp.state import Store
from wasp.storage.db import Database
from wasp.web.insights import Insights


class Clock:
    def __init__(self, start):
        self.t = start

    def __call__(self):
        return self.t


def noon():
    d = datetime.now()
    return datetime(d.year, d.month, d.day, 12, 0, 0).timestamp()


def make(tmp_path, start=None):
    clock = Clock(start or noon())
    store = Store()
    db = Database(tmp_path / "wasp.db")
    ins = Insights(store, db, tmp_path / "data", clock=clock)
    ins.tick()
    return ins, store, db, clock


def run(ins, clock, seconds, step=1.0):
    for _ in range(int(seconds / step)):
        clock.t += step
        ins.tick()


def worker(items, track=1):
    return {"id": f"P{track}", "track_id": track, "status": "VIOLATION", "items": items}


def test_timeline_merges_levels_and_keeps_one_hour(tmp_path):
    ins, store, _, clock = make(tmp_path)
    store.set_decision({"risk": "LOW"})
    run(ins, clock, 10)
    store.set_decision({"risk": "HIGH"})
    run(ins, clock, 5)
    segs = ins.snapshot()["timeline"]["segments"]
    assert [s[2] for s in segs][-2:] == [0, 2]
    assert segs[-1][1] == 0
    run(ins, clock, 4000)
    segs = ins.snapshot()["timeline"]["segments"]
    assert segs[0][0] >= -3600
    assert len(segs) == 1


def test_safe_time_resets_on_high_and_tracks_best(tmp_path):
    ins, store, _, clock = make(tmp_path)
    store.set_decision({"risk": "LOW"})
    run(ins, clock, 120)
    store.set_decision({"risk": "HIGH"})
    run(ins, clock, 10)
    snap = ins.snapshot()["safe"]
    assert snap["alarm"] is True and snap["current_s"] == 0
    assert snap["best_today_s"] >= 120
    store.set_decision({"risk": "MEDIUM"})
    run(ins, clock, 30)
    snap = ins.snapshot()["safe"]
    assert snap["alarm"] is False
    assert 29 <= snap["current_s"] <= 31
    assert snap["since"] is not None


def test_compliance_per_item_and_overall(tmp_path):
    ins, store, _, clock = make(tmp_path)
    store.set_decision({"risk": "HIGH"})
    store.set_cv({"online": True, "persons": [worker({"helmet": "worn", "vest": "missing", "goggles": "not_visible"})]})
    run(ins, clock, 10)
    store.set_cv({"online": True, "persons": [worker({"helmet": "worn", "vest": "worn"}, track=2)]})
    run(ins, clock, 10)
    comp = ins.snapshot()["compliance"]
    assert comp["items"]["helmet"] == 100
    assert comp["items"]["vest"] == 50
    assert comp["items"]["goggles"] is None
    assert comp["overall"] == 50
    summary = ins.snapshot()["summary"]
    assert summary["people_seen"] == 2
    assert summary["most_missed"] == "vest"
    assert summary["worst_hour"] == "12:00\u201313:00"


def test_too_far_and_offline_are_not_counted(tmp_path):
    ins, store, _, clock = make(tmp_path)
    store.set_cv({"online": True, "persons": [{"id": "P1", "too_far": True, "items": {"helmet": "missing"}}]})
    run(ins, clock, 10)
    store.set_cv({"online": False, "persons": [worker({"helmet": "missing"})]})
    run(ins, clock, 10)
    assert ins.snapshot()["compliance"]["observed_s"] == 0


def test_snapshot_saved_for_new_risk_events_only(tmp_path):
    ins, store, db, clock = make(tmp_path)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    meta = {"persons": [{"items": {"helmet": "missing", "gloves": "missing"},
                         "zones": {"helmet": [[200, 40, 300, 140]], "gloves": [[150, 300, 210, 360]]}}]}
    store.set_live(frame, meta, 1)
    db.log_alert("RISK_HIGH", "P1 helmet missing")
    db.log_alert("RISK_CLEARED", "Back to LOW.")
    run(ins, clock, 2)
    ids = [r["id"] for r in db.query("SELECT id FROM alerts ORDER BY id")]
    assert ins.has_snapshot(ids[0])
    assert not ins.has_snapshot(ids[1])
    import cv2
    img = cv2.imread(str(ins.snapshot_path(ids[0])))
    assert img.shape[1] == 320 and img.shape[0] == 240


def test_events_before_start_are_not_snapshotted(tmp_path):
    clock = Clock(noon())
    store = Store()
    db = Database(tmp_path / "wasp.db")
    db.log_alert("RISK_HIGH", "old")
    store.set_live(np.zeros((480, 640, 3), dtype=np.uint8), {}, 1)
    ins = Insights(store, db, tmp_path / "data", clock=clock)
    run(ins, clock, 2)
    old_id = db.query("SELECT id FROM alerts")[0]["id"]
    assert not ins.has_snapshot(old_id)


def insert(db, table, rows):
    con = sqlite3.connect(db.path)
    if table == "alerts":
        con.executemany("INSERT INTO alerts (timestamp, alert_type, details) VALUES (?, ?, 'x')", rows)
    else:
        con.executemany("INSERT INTO agent_decisions (timestamp, risk_level) VALUES (?, ?)", rows)
    con.commit()
    con.close()


def stamp(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def test_alarm_counts_ignore_30s_repeats(tmp_path):
    ins, _, db, clock = make(tmp_path)
    for t in ("RISK_HIGH", "RISK_HIGH", "RISK_CRITICAL", "RISK_HIGH", "RISK_CLEARED",
              "RISK_HIGH", "RISK_MEDIUM", "RISK_MEDIUM", "RISK_CLEARED", "REPORT_GENERATED"):
        db.log_alert(t, "x")
    clock.t += 10
    ins.tick()
    s = ins.snapshot()["summary"]
    assert s["alerts_high"] == 2 and s["alerts_medium"] == 1


def test_alarm_after_a_long_gap_counts_again(tmp_path):
    base = noon()
    db = Database(tmp_path / "wasp.db")
    insert(db, "alerts", [(stamp(base - 900), "RISK_HIGH"), (stamp(base - 870), "RISK_HIGH"),
                          (stamp(base - 300), "RISK_HIGH"), (stamp(base - 270), "RISK_HIGH")])
    ins = Insights(Store(), db, tmp_path / "data", clock=Clock(base))
    ins.tick()
    assert ins.snapshot()["summary"]["alerts_high"] == 2


def test_timeline_is_rebuilt_from_the_decision_log(tmp_path):
    base = noon()
    db = Database(tmp_path / "wasp.db")
    insert(db, "decisions", [(stamp(base - 1800), "LOW"), (stamp(base - 1740), "LOW"), (stamp(base - 1700), "HIGH"),
                             (stamp(base - 1670), "HIGH"), (stamp(base - 600), "LOW"), (stamp(base - 4000), "HIGH")])
    ins = Insights(Store(), db, tmp_path / "data", clock=Clock(base))
    segs = ins.snapshot()["timeline"]["segments"]
    assert segs == [[-1800, -1700, 0], [-1700, -1580, 2], [-600, -510, 0]]


def test_day_stats_survive_a_restart(tmp_path):
    ins, store, db, clock = make(tmp_path)
    store.set_cv({"online": True, "persons": [worker({"helmet": "worn", "vest": "missing"})]})
    run(ins, clock, 20)
    ins.save()
    again = Insights(store, db, tmp_path / "data", clock=clock)
    assert again.snapshot()["compliance"]["items"]["vest"] == 0
    assert again.snapshot()["summary"]["people_seen"] == 1


def test_old_snapshots_are_purged(tmp_path):
    ins, _, _, clock = make(tmp_path)
    old = ins.snapshot_path(1)
    old.write_bytes(b"x")
    stamp = time.time() - 8 * 86400
    os.utime(old, (stamp, stamp))
    fresh = ins.snapshot_path(2)
    fresh.write_bytes(b"x")
    clock.t = time.time()
    ins.purge_old_snapshots()
    assert not old.exists() and fresh.exists()
