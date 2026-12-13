def is_inside(inner_box, outer_box):
    ix1, iy1, ix2, iy2 = inner_box
    ox1, oy1, ox2, oy2 = outer_box
    center_x = (ix1 + ix2) / 2
    center_y = (iy1 + iy2) / 2
    return ox1 <= center_x <= ox2 and oy1 <= center_y <= oy2


def expand_box(box, margin=25):
    x1, y1, x2, y2 = box
    return [max(0, x1 - margin), max(0, y1 - margin), x2 + margin, y2 + margin]


ALL_ITEMS = ("helmet", "vest", "goggles", "gloves", "boots")
PRIMARY = ("helmet", "vest")

BOX_ZONES = {
    "head": {"helmet": (0.00, 0.80, 0.0), "goggles": (0.00, 0.80, 0.0)},
    "torso": {"helmet": (0.00, 0.35, 0.0), "goggles": (0.00, 0.35, 0.0), "vest": (0.25, 0.95, 0.0)},
    "full": {
        "helmet": (0.00, 0.35, 0.0),
        "goggles": (0.00, 0.35, 0.0),
        "vest": (0.25, 0.78, 0.0),
        "gloves": (0.35, 0.80, 0.20),
        "boots": (0.65, 1.00, 0.0),
    },
}


def get_effective_segment(person_box, frame_shape):
    frame_h = frame_shape[0]
    x1, y1, x2, y2 = person_box
    w = max(1, x2 - x1)
    h = max(1, y2 - y1)
    cut_bottom = y2 >= frame_h - 0.02 * frame_h
    ratio = h / w
    if cut_bottom and ratio < 1.4:
        return "head"
    if cut_bottom:
        return "torso"
    if ratio >= 1.8:
        return "full"
    return "torso"


def box_zones(person_box, segment):
    x1, y1, x2, y2 = person_box
    w = max(1, x2 - x1)
    h = max(1, y2 - y1)
    zones = {}
    for item, (top, bottom, widen) in BOX_ZONES.get(segment, {}).items():
        zones[item] = [[x1 - widen * w, y1 + top * h, x2 + widen * w, y1 + bottom * h]]
    return zones


def center(bbox):
    return ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)


def inside(point, zone):
    return zone[0] <= point[0] <= zone[2] and zone[1] <= point[1] <= zone[3]


def item_states(zones, ppe_items, supported):
    states = {}
    for item in ALL_ITEMS:
        if item not in supported:
            states[item] = "na"
        elif item not in zones:
            states[item] = "not_visible"
        else:
            hit = any(
                d["class_name"] == item
                and any(inside(center(d["bbox"]), z) for z in zones[item])
                for d in ppe_items
            )
            states[item] = "worn" if hit else "missing"
    return states


def summarize(states, too_far=False):
    if too_far:
        return {"present": [], "missing": [], "vest_unverified": False, "status": "TOO_FAR"}
    present = [i for i in ALL_ITEMS if states.get(i) == "worn"]
    missing = [i for i in ALL_ITEMS if states.get(i) == "missing"]
    vest_unverified = states.get("vest") == "not_visible"
    if any(m in PRIMARY for m in missing):
        status = "VIOLATION"
    elif missing or vest_unverified:
        status = "WARN"
    else:
        status = "SAFE"
    return {"present": present, "missing": missing, "vest_unverified": vest_unverified, "status": status}


def assess_person(person_box, ppe_items, segment, supported):
    zones = box_zones(expand_box(person_box, margin=30), segment)
    states = item_states(zones, ppe_items, supported)
    out = summarize(states)
    out["items"] = states
    return out


def get_body_zones(person_box):
    return box_zones(person_box, "full")
