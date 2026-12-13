import threading
import time
from datetime import datetime

from wasp.vision.guidance import compute_guidance


class CvSimulator(threading.Thread):
    def __init__(self, store) -> None:
        super().__init__(daemon=True, name="cv-sim")
        self.store = store

    def run(self) -> None:
        scenario = 0
        while True:
            scenario = (scenario + 1) % 4
            now = datetime.now().strftime("%H:%M:%S")
            if scenario == 0:
                persons = []
                classes = ["gloves", "goggles", "helmet", "vest"]
            elif scenario == 1:
                persons = [{
                    "id": "P1", "bbox": [120, 70, 420, 480], "confidence": 0.96,
                    "track_id": 1, "segment": "full", "framing": "full", "pose": False,
                    "items": {"helmet": "worn", "vest": "worn", "goggles": "worn", "gloves": "worn", "boots": "na"},
                    "present": ["helmet", "vest", "goggles", "gloves"], "missing": [],
                    "vest_unverified": False, "status": "SAFE", "too_far": False,
                }]
                classes = ["gloves", "goggles", "helmet", "vest"]
            elif scenario == 2:
                persons = [{
                    "id": "P1", "bbox": [120, 70, 420, 480], "confidence": 0.94,
                    "track_id": 1, "segment": "full", "framing": "full", "pose": False,
                    "items": {"helmet": "missing", "vest": "worn", "goggles": "missing", "gloves": "missing", "boots": "na"},
                    "present": ["vest"], "missing": ["helmet", "goggles", "gloves"], "vest_unverified": False,
                    "status": "VIOLATION", "too_far": False,
                }]
                classes = ["gloves", "goggles", "helmet", "vest"]
            else:
                persons = [{
                    "id": "P1", "bbox": [220, 30, 420, 300], "confidence": 0.92,
                    "track_id": 1, "segment": "head", "framing": "head", "pose": False,
                    "items": {"helmet": "worn", "vest": "not_visible", "goggles": "worn", "gloves": "not_visible", "boots": "na"},
                    "present": ["helmet", "goggles"], "missing": [], "vest_unverified": True,
                    "status": "WARN", "too_far": False,
                }]
                classes = ["gloves", "goggles", "helmet", "vest"]
            guidance = compute_guidance(persons, set(classes))
            self.store.set_cv({
                "online": True, "source": "simulated", "person_count": len(persons),
                "persons": persons, "fps": 0.0, "gpu": None, "classes": classes,
                "last_update": now, "model": "simulated", "pose": False,
                "guidance": guidance, "timing": {}, "capture": {"source": "simulated", "fps_actual": 0.0, "fourcc": "SIM"},
            })
            time.sleep(5)
