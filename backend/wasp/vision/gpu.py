import subprocess
import threading
import time


class GpuMonitor(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="gpu-monitor")
        self._value = None

    @property
    def value(self):
        return self._value

    def run(self):
        while True:
            try:
                result = subprocess.run(
                    ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                    timeout=0.5,
                )
                self._value = int(float(result.stdout.strip().splitlines()[0])) if result.returncode == 0 else None
            except Exception:
                self._value = None
            time.sleep(2.0)
