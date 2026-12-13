import threading
import time
from datetime import datetime


class CvSimulator(threading.Thread):
    def __init__(self, store) -> None:
        super().__init__(daemon=True, name="cv-sim")
        self.store = store

    def run(self) -> None:
        scenario = 0
        while True:
            scenario = (scenario + 1) % 3
            now = datetime.now().strftime("%H:%M:%S")
            if scenario == 0:
                persons = []
                classes = ["boots", "gloves", "goggles", "helmet", "vest"]
            elif scenario == 1:
                persons = [{
                    "id": "P1", "bbox": [120, 70, 420, 480], "confidence": 0.96,
                    "segment": "full", "present": ["helmet", "vest", "goggles", "gloves", "boots"],
                    "missing": [], "vest_unverified": False, "status": "SAFE",
                }]
                classes = ["boots", "gloves", "goggles", "helmet", "vest"]
            else:
                persons = [{
                    "id": "P1", "bbox": [120, 70, 420, 480], "confidence": 0.94,
                    "segment": "full", "present": ["vest", "boots"],
                    "missing": ["helmet", "goggles", "gloves"], "vest_unverified": False,
                    "status": "VIOLATION",
                }]
                classes = ["boots", "gloves", "goggles", "helmet", "vest"]
            self.store.set_cv({
                "online": True, "source": "simulated", "person_count": len(persons),
                "persons": persons, "fps": 0.0, "gpu": None, "classes": classes,
                "last_update": now,
            })
            time.sleep(5)
