import json
import logging
import threading
import time

import serial

log = logging.getLogger("wasp.comm")


class SerialReader(threading.Thread):
    def __init__(self, cfg, manager) -> None:
        super().__init__(daemon=True, name="serial")
        self.cfg = cfg
        self.manager = manager
        self.handle = None

    def run(self) -> None:
        while True:
            try:
                ser = serial.Serial(self.cfg.serial_port, self.cfg.serial_baud, timeout=1)
                self.handle = ser
                log.info("connected to %s at %s baud", self.cfg.serial_port, self.cfg.serial_baud)
                while True:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        try:
                            data = json.loads(line)
                            self.manager.submit("serial", data)
                        except json.JSONDecodeError:
                            pass
            except Exception as exc:
                self.handle = None
                log.warning("serial unavailable: %s; waiting for %s", type(exc).__name__, self.cfg.serial_port)
                time.sleep(1)

    def send(self, cmd: str) -> bool:
        if self.handle is None or not getattr(self.handle, "is_open", False):
            return False
        try:
            self.handle.write((cmd.upper() + "\n").encode("ascii"))
            self.handle.flush()
            return True
        except (serial.SerialException, OSError):
            return False
