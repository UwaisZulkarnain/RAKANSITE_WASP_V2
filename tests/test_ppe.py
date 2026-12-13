from wasp.vision.ppe import assess_person


PERSON = [100, 100, 300, 500]
SUPPORTED = {"helmet", "vest", "goggles", "gloves"}


def item(name, cx, cy):
    return {
        "class_name": name,
        "bbox": [cx - 10, cy - 10, cx + 10, cy + 10],
        "confidence": 0.9,
    }


def test_gloves_in_hands_zone_present_for_full_segment():
    result = assess_person(PERSON, [item("gloves", 120, 380)], "full", SUPPORTED)
    assert "gloves" in result["present"]


def test_gloves_in_head_area_missing_for_full_segment():
    result = assess_person(PERSON, [item("gloves", 200, 120)], "full", SUPPORTED)
    assert "gloves" in result["missing"]


def test_gloves_not_required_for_torso_segment():
    result = assess_person(PERSON, [], "torso", SUPPORTED)
    assert "gloves" not in result["missing"]


def test_full_segment_missing_only_gloves_warn():
    items = [
        item("helmet", 200, 150),
        item("vest", 200, 300),
        item("goggles", 200, 170),
    ]
    result = assess_person(PERSON, items, "full", SUPPORTED)
    assert result["missing"] == ["gloves"]
    assert result["status"] == "WARN"


def test_missing_helmet_in_torso_is_violation():
    items = [item("vest", 200, 300), item("goggles", 200, 170)]
    result = assess_person(PERSON, items, "torso", SUPPORTED)
    assert result["status"] == "VIOLATION"


def test_boots_not_required_without_boots_support():
    result = assess_person(PERSON, [], "full", SUPPORTED)
    assert "boots" not in result["missing"]


def test_old_model_boots_in_foot_zone_and_no_gloves_requirement():
    supported = {"helmet", "vest", "goggles", "boots"}
    result = assess_person(PERSON, [item("boots", 200, 430)], "full", supported)
    assert "boots" in result["present"]
    assert "gloves" not in result["missing"]


def test_head_segment_missing_list_empty_but_vest_unverified():
    items = [item("helmet", 200, 150), item("goggles", 200, 170)]
    result = assess_person(PERSON, items, "head", SUPPORTED)
    assert result["missing"] == []
    assert result["vest_unverified"] is True
    assert result["status"] == "WARN"
