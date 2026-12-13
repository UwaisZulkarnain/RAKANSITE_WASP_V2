import base64
import json

import cv2
import numpy as np

from wasp.vision.overlay import build_overlay, person_overlay
from wasp.web.live import LiveFeed


class FakeStore:
    def __init__(self):
        self.value = (None, None, 0)

    def live(self):
        return self.value


def person():
    return {
        "id": "P3", "track_id": 3, "status": "VIOLATION", "framing": "head", "too_far": False,
        "bbox": [10.4, 20.6, 200.2, 400.9],
        "items": {"helmet": "missing", "vest": "not_visible", "goggles": "worn", "gloves": "not_visible", "boots": "na"},
        "zones": {"helmet": [[50.2, 10.1, 150.7, 80.3]], "goggles": [[60.0, 50.0, 140.0, 70.0]]},
        "kp": {"nose": (100.4, 60.6), "l_eye": (90.0, 55.0)},
    }


def test_person_overlay_rounds_and_keeps_states():
    o = person_overlay(person())
    assert o["b"] == [10, 21, 200, 401]
    assert o["zones"]["helmet"] == [[50, 10, 151, 80]]
    assert o["kp"]["nose"] == [100, 61]
    assert o["items"]["helmet"] == "missing"
    assert o["tid"] == 3


def test_build_overlay_shape_and_default_guidance():
    det = {"class_name": "goggles", "confidence": 0.8567, "bbox": [60.2, 50, 140, 70]}
    meta = build_overlay([person()], [det], None, (480, 640, 3), 7, fps=14.26, latency_ms=71.8, pose=True)
    assert meta["fid"] == 7 and meta["w"] == 640 and meta["h"] == 480
    assert meta["items"][0] == {"c": "goggles", "conf": 0.86, "b": [60, 50, 140, 70]}
    assert meta["guidance"]["code"] == "NONE"
    assert meta["fps"] == 14.3 and meta["lat"] == 72 and meta["pose"] is True
    json.dumps(meta)


def test_live_feed_encodes_once_per_frame(monkeypatch):
    import wasp.web.live as live
    calls = []
    real = live.cv2.imencode

    def counting(ext, img, params):
        calls.append(1)
        return real(ext, img, params)

    monkeypatch.setattr(live.cv2, "imencode", counting)
    store = FakeStore()
    feed = LiveFeed(store, quality=70)
    assert feed.packet() is None
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    meta = {"fid": 1, "w": 64, "h": 48, "persons": [], "items": [], "guidance": {"code": "NONE"}}
    store.value = (frame, meta, 1)
    fid, text1 = feed.packet()
    feed.packet()
    assert fid == 1 and len(calls) == 1
    assert text1.startswith("data: ") and text1.endswith("\n\n")
    body = json.loads(text1[len("data: "):])
    assert body["fid"] == 1 and body["w"] == 64
    img = cv2.imdecode(np.frombuffer(base64.b64decode(body["jpeg"]), np.uint8), cv2.IMREAD_COLOR)
    assert img.shape == (48, 64, 3)
    store.value = (frame, {**meta, "fid": 2}, 2)
    assert feed.packet()[0] == 2 and len(calls) == 2


def test_stream_starts_with_retry_then_packet():
    store = FakeStore()
    store.value = (np.zeros((8, 8, 3), np.uint8),
                   {"fid": 5, "w": 8, "h": 8, "persons": [], "items": [], "guidance": {}}, 5)
    gen = LiveFeed(store).stream()
    assert next(gen).startswith("retry:")
    assert next(gen).startswith("data: ")
    gen.close()
