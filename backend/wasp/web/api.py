from dataclasses import asdict


EVENT_ROWS = 600
EVENT_GROUPS = 60


def group_alerts(rows, limit=EVENT_GROUPS):
    """Merge back-to-back identical alerts (newest first) into one entry with a count.
    The engine repeats RISK_HIGH every 30 s while an alarm stays on; the table keeps every row."""
    groups = []
    for row in rows:
        last = groups[-1] if groups else None
        if last and last.get("alert_type") == row.get("alert_type") and last.get("details") == row.get("details"):
            last["count"] += 1
            last["first"] = row.get("timestamp")
            continue
        if len(groups) >= limit:
            break
        groups.append({**row, "count": 1, "first": row.get("timestamp")})
    return groups


def legacy_sensor(s):
    return {
        "temperature": s.get("temperature"),
        "humidity": s.get("humidity"),
        "motion": s.get("motion", 0),
        "ir": 0,
        "sound": s.get("sound", 0),
        "gas_level": s.get("gas_raw"),
        "air_quality": s.get("gas_raw"),
        "gas_mv": s.get("gas_mv"),
        "dht_ok": s.get("dht_ok"),
        "uptime_s": s.get("uptime_s"),
        "last_update": s.get("last_update"),
    }


def legacy_cv(cv):
    persons = []
    for p in cv.get("persons") or []:
        present = set(p.get("present", []))
        persons.append({
            "person_id": p["id"],
            "status": p["status"],
            "violations": [f"Missing {m}" for m in p.get("missing", [])],
            "ppe": {i: i in present for i in ("helmet", "vest", "goggles", "boots", "gloves")},
            "effective_segment": p.get("segment"),
        })
    ps = cv.get("persons") or []
    def all_present(item):
        return True if not ps else all(item in p.get("present", []) for p in ps)
    return {
        "person_count": cv.get("person_count", 0),
        "persons": persons,
        "any_violation": any(p["status"] == "VIOLATION" for p in ps),
        "global_helmet": all_present("helmet"),
        "global_vest": all_present("vest"),
        "global_goggles": all_present("goggles"),
        "global_gloves": all_present("gloves"),
        "global_boots": all_present("boots"),
        "inspection_mode": ps[0].get("segment") if ps else "none",
        "last_update": cv.get("last_update"),
    }


def network_snapshot(ctx):
    network = getattr(ctx, "network", None)
    if network is None:
        return None
    comm = ctx.manager.status()
    serial_alive = bool(((comm.get("sources") or {}).get("serial") or {}).get("alive"))
    snap = network.snapshot(ctx.store.sensor(), serial_alive)
    beacon = getattr(ctx, "beacon", None)
    snap["beacon"] = beacon.status() if beacon else {"enabled": False}
    return snap


def build_state(ctx):
    cfg, store, db, manager = ctx.cfg, ctx.store, ctx.db, ctx.manager
    sensor = store.sensor()
    cv = store.cv()
    decision = store.decision()
    comm = manager.status()
    supported = set(cv.get("classes", []))
    persons = cv.get("persons") or []
    ppe_items = {}
    for item in ("helmet", "vest", "goggles", "gloves", "boots"):
        if item not in supported:
            ppe_items[item] = "na"
        elif not cv.get("online"):
            ppe_items[item] = "unknown"
        elif not persons or all(p.get("status") == "TOO_FAR" for p in persons):
            ppe_items[item] = "unknown"
        elif any(item in p.get("missing", []) for p in persons):
            ppe_items[item] = "missing"
        elif any(item in p.get("items", {}) and p["items"][item] == "worn" for p in persons):
            ppe_items[item] = "ok"
        else:
            ppe_items[item] = "unknown"
    compact_persons = [{
        "id": p["id"], "status": p["status"], "segment": p["segment"],
        "present": p["present"], "missing": p["missing"],
        "vest_unverified": p["vest_unverified"], "confidence": p["confidence"],
        "items": p.get("items", {}),
        "framing": p.get("framing", p["segment"]),
        "too_far": p.get("too_far", False),
        "track_id": p.get("track_id"),
        "pose": p.get("pose", False),
    } for p in persons]
    cv_public = {**cv, "persons": compact_persons}
    cv_public.pop("bbox", None)
    alerts = group_alerts(db.recent_alerts(EVENT_ROWS, today_only=True))
    advisory = getattr(ctx, "advisory", None)
    insights = getattr(ctx, "insights", None)
    for alert in alerts:
        alert["snap"] = bool(insights and insights.has_snapshot(alert.get("id")))
    return {
        "ts": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "version": __import__("wasp").__version__,
        "sensor": sensor,
        "comm": comm,
        "network": network_snapshot(ctx),
        "mode": ctx.mode_controller.status(sensor, comm),
        "cv": cv_public,
        "decision": decision,
        "last_spoken": store.last_spoken(),
        "ppe": {"supported": sorted(supported), "items": ppe_items},
        "thresholds": asdict(cfg.th),
        "alerts": alerts,
        "advisory": advisory.current() if advisory is not None else None,
        "system": {
            "cuda": bool(__import__("torch").cuda.is_available()),
            "gpu": cv.get("gpu"), "fps": cv.get("fps"), "camera": cv.get("source"),
            "model": cv.get("model"),
            "ml": False, "llm": False, "cloud": cfg.cloud_enabled,
        },
    }
