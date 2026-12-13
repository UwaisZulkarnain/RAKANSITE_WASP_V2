import json
import time
from datetime import datetime

import serial


PORT = "COM10"
BAUD = 115200
DURATION_S = 60
LOG_PATH = "tools/sensor_log.txt"


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def open_port():
    port = serial.Serial(PORT, BAUD, timeout=0.1, write_timeout=1)
    port.dtr = False
    port.rts = False
    time.sleep(0.1)
    port.rts = True
    time.sleep(0.1)
    port.rts = False
    port.dtr = True
    time.sleep(0.05)
    port.dtr = False
    return port


def main():
    print("Quick pin schedule (60 seconds):")
    print("  0-60 s   GPIO2 DHT idle, GPIO1 MQ-2 idle, GPIO7 PIR")
    print("Opening COM10 and resetting over DTR/RTS...")

    port = open_port()
    start = time.monotonic()
    next_command = 0
    command_times = [(2, b"STATUS\n"), (55, b"STATUS\n")]
    parse_failures = 0
    json_lines = 0
    reconnect_attempts = 0

    try:
        with open(LOG_PATH, "w", encoding="utf-8", buffering=1) as log:
            while time.monotonic() - start < DURATION_S:
                elapsed = time.monotonic() - start

                while next_command < len(command_times) and elapsed >= command_times[next_command][0]:
                    when, command = command_times[next_command]
                    try:
                        port.write(command)
                        print(f"{timestamp()} sent {command.decode().strip()} at {elapsed:.1f}s")
                    except (serial.SerialException, OSError) as exc:
                        print(f"{timestamp()} command write failed at {when}s: {exc}")
                    next_command += 1

                try:
                    raw = port.readline()
                except (serial.SerialException, OSError) as exc:
                    print(f"{timestamp()} COM10 disconnected; reopening: {exc}")
                    try:
                        port.close()
                    except (serial.SerialException, OSError):
                        pass
                    port = None
                    while time.monotonic() - start < DURATION_S and port is None:
                        try:
                            port = serial.Serial(PORT, BAUD, timeout=0.1, write_timeout=1)
                            reconnect_attempts += 1
                            print(f"{timestamp()} reopened COM10")
                        except (serial.SerialException, OSError):
                            time.sleep(0.5)
                    continue

                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue

                log.write(f"{timestamp()}\t{line}\n")
                try:
                    json.loads(line)
                    json_lines += 1
                except json.JSONDecodeError:
                    parse_failures += 1
                print(line, flush=True)
    finally:
        if port is not None and port.is_open:
            port.close()

    print(f"Capture finished: {json_lines} valid JSON lines, {parse_failures} parse failures.")
    print(f"USB reconnect attempts: {reconnect_attempts}")
    print(f"Raw log: {LOG_PATH}")


if __name__ == "__main__":
    main()
