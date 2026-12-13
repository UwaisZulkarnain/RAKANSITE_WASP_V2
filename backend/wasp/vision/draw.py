import cv2
import numpy as np


STATUS_FONT = cv2.FONT_HERSHEY_SIMPLEX
WHITE = (230, 230, 230)
YELLOW = (0, 196, 245)
RED = (40, 40, 214)
GREEN = (120, 200, 120)


def draw_status_bar(frame, items):
    h, w = frame.shape[:2]
    scale = max(0.45, w / 1400)
    bar_h = int(30 * scale / 0.45)
    roi = frame[h - bar_h:h]
    cv2.addWeighted(np.full_like(roi, 18), 0.78, roi, 0.22, 0, roi)
    x = 10
    baseline_y = h - int(bar_h * 0.32)
    for text, color in items:
        cv2.putText(frame, text, (x, baseline_y), STATUS_FONT, scale, color, 1, cv2.LINE_AA)
        (tw, _), _ = cv2.getTextSize(text, STATUS_FONT, scale, 1)
        x += tw + int(18 * scale / 0.45)
    return frame


def draw_people(frame, persons, items):
    for det in items:
        x1, y1, x2, y2 = map(int, det["bbox"])
        cv2.rectangle(frame, (x1, y1), (x2, y2), (200, 200, 200), 1)
        cv2.putText(frame, "{} {:.2f}".format(det["class_name"], det["confidence"]),
                    (x1, max(12, y1 - 4)), STATUS_FONT, 0.45, (200, 200, 200), 1, cv2.LINE_AA)
    colors = {"SAFE": (170, 170, 170), "WARN": YELLOW, "VIOLATION": RED, "TOO_FAR": (120, 120, 120)}
    for person in persons:
        status = person["status"]
        x1, y1, x2, y2 = map(int, person["bbox"])
        color = colors.get(status, WHITE)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        label = "{} {}".format(person["id"], status)
        (tw, th), _ = cv2.getTextSize(label, STATUS_FONT, 0.55, 2)
        lx1, ly1 = x1, max(0, y1 - th - 8)
        cv2.rectangle(frame, (lx1, ly1), (lx1 + tw + 8, ly1 + th + 8), color, -1)
        text_color = (0, 0, 0) if status == "WARN" else (255, 255, 255)
        cv2.putText(frame, label, (lx1 + 4, ly1 + th + 3), STATUS_FONT, 0.55, text_color, 2, cv2.LINE_AA)
    return frame


def draw_banner(frame, guidance):
    level = guidance.get("level", "none")
    if level == "none":
        return frame
    h, w = frame.shape[:2]
    height = max(36, int(36 * w / 640))
    scale = max(0.65, w / 1000)
    if level == "alarm":
        bg, text_color = RED, (255, 255, 255)
    elif level == "warn":
        bg, text_color = YELLOW, (0, 0, 0)
    else:
        bg, text_color = (24, 24, 24), GREEN
    cv2.rectangle(frame, (0, 0), (w, height), bg, -1)
    text = guidance["text"]
    (tw, th), _ = cv2.getTextSize(text, STATUS_FONT, scale, 2)
    cv2.putText(frame, text, (max(5, (w - tw) // 2), (height + th) // 2),
                STATUS_FONT, scale, text_color, 2, cv2.LINE_AA)
    if guidance.get("sub"):
        sub_h = max(24, int(height * 0.65))
        cv2.rectangle(frame, (0, height), (w, height + sub_h), (24, 24, 24), -1)
        sub_scale = scale * 0.55
        sub = guidance["sub"]
        (stw, sth), _ = cv2.getTextSize(sub, STATUS_FONT, sub_scale, 1)
        cv2.putText(frame, sub, (max(5, (w - stw) // 2), height + (sub_h + sth) // 2),
                    STATUS_FONT, sub_scale, YELLOW, 1, cv2.LINE_AA)
    return frame
