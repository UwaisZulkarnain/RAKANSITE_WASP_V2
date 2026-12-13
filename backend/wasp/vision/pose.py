import math

KP = {"nose": 0, "l_eye": 1, "r_eye": 2, "l_ear": 3, "r_ear": 4, "l_sh": 5, "r_sh": 6,
      "l_el": 7, "r_el": 8, "l_wr": 9, "r_wr": 10, "l_hip": 11, "r_hip": 12,
      "l_knee": 13, "r_knee": 14, "l_ank": 15, "r_ank": 16}
HEAD = ("nose", "l_eye", "r_eye", "l_ear", "r_ear")


def visible_points(xy, conf, frame_w, frame_h, min_conf):
    pts = {}
    for name, i in KP.items():
        x, y = float(xy[i][0]), float(xy[i][1])
        if float(conf[i]) >= min_conf and 0 <= x < frame_w and 0 <= y < frame_h:
            pts[name] = (x, y)
    return pts


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _mean(points):
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def head_size(pts, box):
    sizes = []
    if "l_ear" in pts and "r_ear" in pts:
        sizes.append(_dist(pts["l_ear"], pts["r_ear"]))
    if "l_eye" in pts and "r_eye" in pts:
        sizes.append(_dist(pts["l_eye"], pts["r_eye"]) * 2.5)
    if "l_sh" in pts and "r_sh" in pts:
        sizes.append(_dist(pts["l_sh"], pts["r_sh"]) * 0.55)
    return max(sizes) if sizes else 0.25 * max(1.0, box[2] - box[0])


def pose_zones(pts, box):
    hs = head_size(pts, box)
    zones = {}
    head_pts = [pts[n] for n in HEAD if n in pts]
    if head_pts:
        cx, cy = _mean(head_pts)
        zones["helmet"] = [[cx - 1.1 * hs, cy - 1.8 * hs, cx + 1.1 * hs, cy + 0.3 * hs]]
        eyes = [pts[n] for n in ("l_eye", "r_eye") if n in pts]
        if eyes:
            ex, ey = _mean(eyes)
            zones["goggles"] = [[ex - 1.0 * hs, ey - 0.6 * hs, ex + 1.0 * hs, ey + 0.6 * hs]]
    if "l_sh" in pts and "r_sh" in pts:
        hips = [pts[n] for n in ("l_hip", "r_hip") if n in pts]
        if hips:
            sw = _dist(pts["l_sh"], pts["r_sh"])
            left = min(pts["l_sh"][0], pts["r_sh"][0]) - 0.2 * sw
            right = max(pts["l_sh"][0], pts["r_sh"][0]) + 0.2 * sw
            top = min(pts["l_sh"][1], pts["r_sh"][1]) - 0.15 * sw
            bottom = max(p[1] for p in hips) + 0.1 * sw
            zones["vest"] = [[left, top, right, bottom]]
    wrists = [pts[n] for n in ("l_wr", "r_wr") if n in pts]
    if wrists:
        zones["gloves"] = [[x - 0.9 * hs, y - 0.9 * hs, x + 0.9 * hs, y + 0.9 * hs] for x, y in wrists]
    ankles = [pts[n] for n in ("l_ank", "r_ank") if n in pts]
    if ankles:
        zones["boots"] = [[x - 1.0 * hs, y - 0.6 * hs, x + 1.0 * hs, y + 1.0 * hs] for x, y in ankles]
    return zones


def pose_framing(pts):
    if "l_ank" in pts or "r_ank" in pts:
        return "full"
    if "l_hip" in pts or "r_hip" in pts:
        return "torso"
    if any(n in pts for n in HEAD) or "l_sh" in pts or "r_sh" in pts:
        return "head"
    return None
