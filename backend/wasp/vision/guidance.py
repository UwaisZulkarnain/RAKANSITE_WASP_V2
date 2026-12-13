from wasp.vision.ppe import PRIMARY

FULL_CHECK_ITEMS = ("vest", "gloves", "boots")


def compute_guidance(persons, supported):
    if not persons:
        return {"code": "NONE", "level": "none", "text": "", "sub": ""}
    checkable = [p for p in persons if p["status"] != "TOO_FAR"]
    if not checkable:
        return {"code": "MOVE_CLOSER", "level": "warn", "text": "MOVE CLOSER - TOO FAR TO CHECK PPE", "sub": ""}
    missing = sorted({m for p in checkable for m in p["missing"]}, key=lambda m: (m not in PRIMARY, m))
    needs_step_back = any(
        p["items"].get(i) == "not_visible"
        for p in checkable
        for i in FULL_CHECK_ITEMS
        if i in supported
    )
    sub = "STEP BACK FOR A FULL-BODY CHECK" if needs_step_back else ""
    if missing:
        level = "alarm" if any(m in PRIMARY for m in missing) else "warn"
        return {"code": "PPE_MISSING", "level": level, "text": "PPE MISSING: " + ", ".join(m.upper() for m in missing), "sub": sub}
    if needs_step_back:
        return {"code": "STEP_BACK", "level": "warn", "text": "STEP BACK - SHOW FULL BODY FOR A FULL PPE CHECK", "sub": ""}
    return {"code": "CLEAR", "level": "ok", "text": "ALL PPE CLEAR", "sub": ""}
