import threading
import time

import cv2


class FrameGrabber(threading.Thread):
    def __init__(self, cfg):
        super().__init__(daemon=True, name="camera")
        self.cfg = cfg
        self._lock = threading.Lock()
        self._frame = None
        self._frame_id = 0
        self._ts = 0.0
        self._cap = None
        self._source = None
        self._width = 0
        self._height = 0
        self._fourcc = ""
        self._fps_actual = 0.0
        self._fps_start = time.monotonic()
        self._fps_count = 0

    def open(self):
        if self.cfg.use_xiao_cam:
            cap = cv2.VideoCapture(self.cfg.xiao_stream_url)
            if cap.isOpened():
                ret, frame = cap.read()
                if ret:
                    self._cap = cap
                    self._source = "xiao"
                    self._record_camera(frame)
                    return
                cap.release()
        for idx in self.cfg.camera_indices:
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.cam_width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.cam_height)
            cap.set(cv2.CAP_PROP_FPS, self.cfg.cam_fps)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if cap.isOpened():
                ret, frame = cap.read()
                if ret:
                    self._cap = cap
                    self._source = "webcam:{}".format(idx)
                    self._record_camera(frame)
                    return
            cap.release()
        self._cap = None
        self._source = None

    def _record_camera(self, frame):
        self._width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self._height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        value = int(self._cap.get(cv2.CAP_PROP_FOURCC))
        self._fourcc = "".join(chr((value >> (8 * i)) & 0xFF) for i in range(4)).strip("\x00")
        with self._lock:
            self._frame = frame.copy()
            self._frame_id += 1
            self._ts = time.monotonic()

    def run(self):
        last_retry = 0.0
        while True:
            if self._cap is None:
                now = time.monotonic()
                if now - last_retry >= 30.0:
                    last_retry = now
                    self.open()
                time.sleep(0.5)
                continue
            ok, frame = self._cap.read()
            if not ok:
                self._cap.release()
                self._cap = None
                self._source = None
                continue
            now = time.monotonic()
            with self._lock:
                self._frame = frame.copy()
                self._frame_id += 1
                self._ts = now
                self._fps_count += 1
            if now - self._fps_start >= 1.0:
                self._fps_actual = self._fps_count / (now - self._fps_start)
                self._fps_count = 0
                self._fps_start = now

    def latest(self):
        with self._lock:
            if self._frame is None:
                return None, 0, 0.0
            return self._frame.copy(), self._frame_id, self._ts

    def info(self):
        with self._lock:
            return {
                "source": self._source,
                "width": self._width,
                "height": self._height,
                "fps_target": self.cfg.cam_fps,
                "fps_actual": round(self._fps_actual, 1),
                "fourcc": self._fourcc,
                "online": self._cap is not None,
            }
