def is_inside(inner_box, outer_box):
    ix1, iy1, ix2, iy2 = inner_box
    ox1, oy1, ox2, oy2 = outer_box
    center_x = (ix1 + ix2) / 2
    center_y = (iy1 + iy2) / 2
    return ox1 <= center_x <= ox2 and oy1 <= center_y <= oy2


def expand_box(box, margin=25):
    x1, y1, x2, y2 = box
    return [max(0, x1 - margin), max(0, y1 - margin), x2 + margin, y2 + margin]


def get_body_zones(person_box):
    x1, y1, x2, y2 = person_box
    height = max(1, y2 - y1)
    return {
        "head": [x1, y1, x2, y1 + int(height * 0.35)],
        "torso": [x1, y1 + int(height * 0.25), x2, y1 + int(height * 0.78)],
        "foot": [x1, y1 + int(height * 0.65), x2, y2],
    }


def match_ppe_to_zone(ppe_box, zone_box):
    px1, py1, px2, py2 = ppe_box
    zx1, zy1, zx2, zy2 = zone_box
    cx = (px1 + px2) / 2
    cy = (py1 + py2) / 2
    return zx1 <= cx <= zx2 and zy1 <= cy <= zy2


def get_effective_segment(person_box, frame_shape):
    frame_h = frame_shape[0]
    x1, y1, x2, y2 = person_box
    person_h = max(1, y2 - y1)
    ratio = person_h / max(1, frame_h)
    if ratio < 0.45:
        return "head"
    if ratio < 0.70:
        return "torso"
    return "full"
