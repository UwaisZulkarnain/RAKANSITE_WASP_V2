import json
import sys
import time

import serial

PORT, BAUD = "COM10", 115200
EPOCH = 1_765_000_000


class Link:
    def __init__(self):
        self.port = serial.Serial(PORT, BAUD, timeout=0.2)
        self.rev = int(time.time()) - EPOCH

    def send_mode(self, mode, copy):
        self.rev += 1
        self.port.write(f"MODE {mode} {copy} {self.rev}\n".encode("ascii"))
        self.port.flush()

    def samples(self, seconds):
        out = []
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            line = self.port.readline().decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and "seq" in value and "cl_on" in value:
                out.append(value)
        return out


def phase(link, name, mode, copy, seconds, expect_on, expect_growth):
    link.send_mode(mode, copy)
    link.samples(4)
    got = link.samples(seconds)
    if not got:
        print(f"FAIL {name}: no samples")
        return False
    cl_on = {s.get("cl_on") for s in got}
    first, last = got[0].get("cl_ok") or 0, got[-1].get("cl_ok") or 0
    grew = last > first
    ok = cl_on == {1 if expect_on else 0} and grew == expect_growth
    print(f"{'PASS' if ok else 'FAIL'} {name}: mode={got[-1].get('mode')} copy={got[-1].get('copy')} cl_on={sorted(cl_on)} cloud_ok {first}->{last}")
    return ok


def main():
    link = Link()
    time.sleep(2)
    results = [
        phase(link, "AUTO, box OFF, LAN down -> nothing to cloud", "AUTO", 0, 24, False, False),
        phase(link, "LAN, box OFF -> nothing to cloud", "LAN", 0, 16, False, False),
        phase(link, "AUTO, box ON -> sends", "AUTO", 1, 24, True, True),
        phase(link, "AUTO, box OFF again -> stops", "AUTO", 0, 20, False, False),
        phase(link, "CLOUD mode -> sends", "CLOUD", 0, 20, True, True),
    ]
    link.send_mode("AUTO", 0)
    link.samples(3)
    link.port.close()
    print("CLOUD GATE CHECK", "PASS" if all(results) else "FAIL")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
