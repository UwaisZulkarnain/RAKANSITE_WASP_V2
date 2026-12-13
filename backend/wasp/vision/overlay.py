def _r(v):
    return int(round(float(v)))


def person_overlay(p):
    return {
        "id": p["id"],
        "tid": p.get("track_id"),
        "status": p["status"],
        "framing": p.get("framing") or p.get("segment"),
        "too_far": bool(p.get("too_far")),
        "b": [_r(v) for v in p["bbox"]],
        "items": dict(p.get("items") or {}),
        "zones": {k: [[_r(v) for v in z] for z in zs] for k, zs in (p.get("zones") or {}).items()},
        "kp": {k: [_r(xy[0]), _r(xy[1])] for k, xy in (p.get("kp") or {}).items()},
    }


def build_overlay(persons, items, guidance, frame_shape, frame_id, fps=None, latency_ms=None, pose=False):
    h, w = frame_shape[:2]
    return {
        "fid": int(frame_id),
        "w": int(w),
        "h": int(h),
        "persons": [person_overlay(p) for p in persons],
        "items": [{"c": d["class_name"], "conf": round(float(d["confidence"]), 2), "b": [_r(v) for v in d["bbox"]]} for d in items],
        "guidance": guidance or {"code": "NONE", "level": "none", "text": "", "sub": ""},
        "fps": None if fps is None else round(float(fps), 1),
        "lat": None if latency_ms is None else _r(latency_ms),
        "pose": bool(pose),
    }
