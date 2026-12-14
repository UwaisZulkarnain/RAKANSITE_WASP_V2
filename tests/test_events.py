from wasp.web.api import group_alerts


def row(i, kind, details="x"):
    return {"id": i, "timestamp": f"2026-12-14 18:{i:02d}:00", "alert_type": kind, "details": details}


def test_back_to_back_repeats_merge_into_one_entry():
    rows = [row(9, "RISK_HIGH"), row(8, "RISK_HIGH"), row(7, "RISK_HIGH"), row(6, "RISK_CLEARED"),
            row(5, "RISK_HIGH"), row(4, "RISK_HIGH", "other reasons")]
    groups = group_alerts(rows)
    assert [(g["id"], g["count"]) for g in groups] == [(9, 3), (6, 1), (5, 1), (4, 1)]
    assert groups[0]["timestamp"] == "2026-12-14 18:09:00"
    assert groups[0]["first"] == "2026-12-14 18:07:00"


def test_limit_counts_groups_and_keeps_them_whole():
    rows = [row(6, "RISK_HIGH"), row(5, "RISK_HIGH"), row(4, "RISK_CLEARED"), row(3, "RISK_CLEARED", "y"),
            row(2, "RISK_MEDIUM"), row(1, "RISK_MEDIUM")]
    groups = group_alerts(rows, limit=2)
    assert [(g["id"], g["count"]) for g in groups] == [(6, 2), (4, 1)]


def test_empty_input():
    assert group_alerts([]) == []
