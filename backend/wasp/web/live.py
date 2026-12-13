import base64
import json
import threading
import time

import cv2


class LiveFeed:
    def __init__(self, store, quality=80, max_fps=30):
        self.store = store
        self.quality = int(quality)
        self.max_fps = max(1, int(max_fps))
        self._lock = threading.Lock()
        self._fid = None
        self._packet = None

    def packet(self):
        frame, meta, fid = self.store.live()
        if frame is None or meta is None:
            return None
        with self._lock:
            if fid != self._fid:
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
                if not ok:
                    return self._packet
                body = dict(meta)
                body["jpeg"] = base64.b64encode(buf.tobytes()).decode("ascii")
                self._packet = (fid, "data: " + json.dumps(body, separators=(",", ":")) + "\n\n")
                self._fid = fid
            return self._packet

    def stream(self):
        yield "retry: 2000\n\n"
        period = 1.0 / self.max_fps
        last_fid, last_sent, last_beat = None, 0.0, time.monotonic()
        while True:
            now = time.monotonic()
            pkt = self.packet()
            if pkt and pkt[0] != last_fid and now - last_sent >= period:
                last_fid, last_sent, last_beat = pkt[0], now, now
                yield pkt[1]
            elif now - last_beat >= 5:
                last_beat = now
                yield ": ping\n\n"
            time.sleep(0.005)
