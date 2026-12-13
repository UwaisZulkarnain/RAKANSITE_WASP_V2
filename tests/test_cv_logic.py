from collections import Counter

import numpy as np

from wasp.vision.guidance import compute_guidance
from wasp.vision.pipeline import assign_items, filter_by_class_conf
from wasp.vision.ppe import assess_person, get_effective_segment, item_states
from wasp.vision.pose import KP, pose_framing, pose_zones, visible_points
from wasp.vision.smoothing import ItemSmoother


SUP = {"helmet", "vest", "goggles", "gloves"}


def det(name, cx, cy, conf=0.9):
    return {"class_name": name, "confidence": conf, "bbox": [cx - 10, cy - 10, cx + 10, cy + 10]}


def kp_arrays(points):
    xy = np.zeros((17, 2), dtype=np.float32)
    conf = np.zeros(17, dtype=np.float32)
    for name, point in points.items():
        i = KP[name]
        xy[i] = point
        conf[i] = 1.0
    return xy, conf


def test_effective_segment():
    assert get_effective_segment([10, 30, 630, 480], (480, 640)) == "head"
    assert get_effective_segment([200, 40, 440, 480], (480, 640)) == "torso"
    assert get_effective_segment([260, 20, 380, 440], (480, 640)) == "full"


def test_screenshot_bug():
    box = [10, 30, 630, 480]
    segment = get_effective_segment(box, (480, 640))
    result = assess_person(box, [det("goggles", 320, 230)], segment, SUP)
    assert result["items"]["goggles"] == "worn"
    assert result["items"]["vest"] == "not_visible"
    assert result["items"]["gloves"] == "not_visible"
    assert result["missing"] == ["helmet"]
    assert result["status"] == "VIOLATION"


def test_pose_close_up():
    points = {
        "nose": (320, 220), "l_eye": (290, 200), "r_eye": (350, 200),
        "l_ear": (260, 210), "r_ear": (380, 210),
        "l_sh": (150, 460), "r_sh": (490, 460),
    }
    xy, conf = kp_arrays(points)
    pts = visible_points(xy, conf, 640, 480, 0.5)
    zones = pose_zones(pts, [100, 100, 540, 470])
    assert "helmet" in zones and "goggles" in zones
    assert "vest" not in zones and "gloves" not in zones and "boots" not in zones
    assert pose_framing(pts) == "head"
    states = item_states(zones, [det("goggles", 320, 200)], SUP)
    assert states["goggles"] == "worn"
    assert states["vest"] == "not_visible"


def test_pose_full_body():
    points = {
        "nose": (320, 60), "l_eye": (310, 55), "r_eye": (330, 55),
        "l_sh": (290, 110), "r_sh": (350, 110),
        "l_hip": (300, 230), "r_hip": (340, 230),
        "l_wr": (270, 240), "r_wr": (370, 240),
        "l_ank": (305, 420), "r_ank": (335, 420),
    }
    xy, conf = kp_arrays(points)
    pts = visible_points(xy, conf, 640, 480, 0.5)
    assert pose_framing(pts) == "full"
    zones = pose_zones(pts, [260, 20, 380, 440])
    assert "vest" in zones and "gloves" in zones and "boots" in zones
    assert item_states(zones, [det("gloves", 372, 242)], SUP)["gloves"] == "worn"
    assert item_states(zones, [det("gloves", 320, 60)], SUP)["gloves"] == "missing"


def test_pose_waist_up():
    points = {
        "nose": (320, 100), "l_sh": (290, 180), "r_sh": (350, 180),
        "l_hip": (300, 300), "r_hip": (340, 300),
    }
    xy, conf = kp_arrays(points)
    pts = visible_points(xy, conf, 640, 480, 0.5)
    zones = pose_zones(pts, [260, 20, 380, 440])
    states = item_states(zones, [det("vest", 320, 220)], SUP)
    assert states["vest"] == "worn"
    assert states["gloves"] == "not_visible"
    assert pose_framing(pts) == "torso"


def test_smoother():
    smoother = ItemSmoother(frames=10, worn_ratio=0.4)
    for _ in range(10):
        state = smoother.update(7, {"helmet": "worn"}, 1.0)["helmet"]
    worn = state
    smoother = ItemSmoother(frames=10, worn_ratio=0.4)
    states = []
    for i in range(10):
        states.append(smoother.update(7, {"helmet": "worn" if i < 4 else "missing"}, 1.0)["helmet"])
    assert states[-1] == "worn"
    smoother = ItemSmoother(frames=10, worn_ratio=0.4)
    states = []
    for i in range(10):
        states.append(smoother.update(7, {"helmet": "worn" if i < 2 else "missing"}, 1.0)["helmet"])
    assert states[-1] == "missing"
    smoother = ItemSmoother(frames=10, worn_ratio=0.4)
    assert smoother.update(8, {"helmet": "not_visible"}, 1.0)["helmet"] == "not_visible"
    raw = {"helmet": "missing"}
    assert smoother.update(None, raw, 2.0) == raw
    smoother.update(9, {"helmet": "worn"}, 1.0)
    smoother.prune(5.0)
    assert 9 not in smoother._hist


def person(status, missing, items, too_far=False):
    return {"status": status, "missing": missing, "items": items, "too_far": too_far}


def test_guidance():
    assert compute_guidance([], SUP)["code"] == "NONE"
    assert compute_guidance([person("TOO_FAR", [], {}, True)], SUP)["code"] == "MOVE_CLOSER"
    g = compute_guidance([person("VIOLATION", ["helmet"], {"vest": "not_visible", "helmet": "missing"}, False)], SUP)
    assert g["code"] == "PPE_MISSING" and g["level"] == "alarm" and "STEP BACK" in g["sub"]
    g = compute_guidance([person("WARN", ["gloves"], {"gloves": "missing"}, False)], SUP)
    assert g["code"] == "PPE_MISSING" and g["level"] == "warn"
    g = compute_guidance([person("WARN", [], {"vest": "not_visible"}, False)], SUP)
    assert g["code"] == "STEP_BACK"
    g = compute_guidance([person("SAFE", [], {"helmet": "worn", "vest": "worn", "gloves": "worn", "boots": "na"}, False)], SUP)
    assert g["code"] == "CLEAR"


def test_assign_items_overlap():
    zones_a = {"helmet": [[0, 0, 100, 100]]}
    zones_b = {"helmet": [[80, 0, 180, 100]]}
    assigned = assign_items([det("helmet", 120, 50)], [zones_a, zones_b])
    assert assigned[0] == [] and len(assigned[1]) == 1


def test_filter_by_class_conf():
    assert filter_by_class_conf([det("helmet", 100, 100, 0.40)], {"helmet": 0.45}) == []
    assert len(filter_by_class_conf([det("gloves", 100, 100, 0.31)], {"gloves": 0.30})) == 1
