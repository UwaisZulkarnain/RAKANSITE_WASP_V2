import json
import logging
import threading
import time

import serial

log = logging.getLogger("wasp.comm")


class SerialReader(threading.Thread):
    def __init__(self, cfg, manager, network=None) -> None:
        super().__init__(daemon=True, name="serial")
        self.cfg = cfg
        self.manager = manager
        self.network = network
        self.handle = None
        self._write_lock = threading.Lock()

    def run(self) -> None:
        while True:
            try:
                ser = serial.Serial(self.cfg.serial_port, self.cfg.serial_baud, timeout=1)
                self.handle = ser
                log.info("connected to %s at %s baud", self.cfg.serial_port, self.cfg.serial_baud)
                while True:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if self.network is not None and self.network.handle_serial(data):
                        continue
                    self.manager.submit("serial", data)
            except Exception as exc:
                self.handle = None
                log.warning("serial unavailable: %s; waiting for %s", type(exc).__name__, self.cfg.serial_port)
                time.sleep(1)

    def _write(self, data: bytes) -> bool:
        handle = self.handle
        if handle is None or not getattr(handle, "is_open", False):
            return False
        try:
            with self._write_lock:
                handle.write(data)
                handle.flush()
            return True
        except (serial.SerialException, OSError):
            return False

    def send(self, cmd: str) -> bool:
        return self._write((cmd.upper() + "\n").encode("ascii"))

    def send_raw(self, line: str) -> bool:
        if not isinstance(line, str) or "\n" in line or "\r" in line:
            return False
        return self._write((line + "\n").encode("utf-8"))