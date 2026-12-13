import json
import time

import serial


def main():
    printed = 0
    deadline = time.monotonic() + 6
    with serial.Serial("COM10", 115200, timeout=0.5) as port:
        while time.monotonic() < deadline and printed < 2:
            line = port.readline().decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            try:
                sample = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(sample, dict):
                continue
            print(json.dumps({
                "keys": sorted(sample.keys()),
                "device_id": sample.get("device_id"),
                "boot_id": sample.get("boot_id"),
                "seq": sample.get("seq"),
            }, sort_keys=True))
            printed += 1
    print("JSON_SAMPLES_PRINTED={}".format(printed))


if __name__ == "__main__":
    main()
