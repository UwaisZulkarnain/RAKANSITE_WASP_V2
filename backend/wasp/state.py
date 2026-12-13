import threading
import time


class Store:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sensor: dict = {}
        self._sensor_at = 0.0
        self._cv: dict = {"online": False, "source": None, "person_count": 0, "persons": [],
                          "fps": 0.0, "gpu": None, "classes": [], "last_update": None}
        self._frame = None
        self._frame_id = 0
        self._live = (None, None, 0)
        self._decision: dict | None = None
        self._last_spoken: dict | None = None

    def update_sensor(self, sample: dict) -> None:
        with self._lock:
            self._sensor.update(sample)
            self._sensor_at = time.monotonic()

    def sensor(self) -> dict:
        with self._lock:
            data = dict(self._sensor)
            at = self._sensor_at
        data["age_s"] = round(time.monotonic() - at, 1) if at else None
        return data

    def set_cv(self, cv: dict) -> None:
        with self._lock:
            self._cv = {**self._cv, **cv}

    def cv(self) -> dict:
        with self._lock:
            return {**self._cv, "persons": [dict(p) for p in self._cv.get("persons", [])]}

    def set_frame(self, frame, frame_id=None) -> None:
        with self._lock:
            self._frame = frame
            if frame_id is not None:
                self._frame_id = frame_id

    def frame(self):
        with self._lock:
            return self._frame

    def frame_with_id(self):
        with self._lock:
            return self._frame, self._frame_id

    def set_live(self, frame, meta, frame_id):
        with self._lock:
            self._live = (frame, meta, frame_id)

    def live(self):
        with self._lock:
            return self._live

    def set_decision(self, decision: dict) -> None:
        with self._lock:
            self._decision = decision

    def decision(self) -> dict | None:
        with self._lock:
            return dict(self._decision) if self._decision else None

    def set_last_spoken(self, key: str, text: str) -> None:
        with self._lock:
            self._last_spoken = {"key": key, "text": text, "at": time.strftime("%H:%M:%S")}

    def last_spoken(self) -> dict | None:
        with self._lock:
            return self._last_spoken
