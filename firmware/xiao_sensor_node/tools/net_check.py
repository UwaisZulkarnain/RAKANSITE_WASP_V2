# diag
import json
import statistics
import time
from datetime import datetime
from pathlib import Path

import serial


PORT = "COM10"
BAUD = 115200
DURATION_S = 90
TOOLS = Path(__file__).resolve().parent
LOG_PATH = TOOLS / "net_check_log.txt"


def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def reset_port(port):
    port.dtr = False
    port.rts = False
    time.sleep(0.1)
    port.rts = True
    time.sleep(0.1)
    port.rts = False
    port.dtr = True
    time.sleep(0.05)
    port.dtr = False


def main():
    port = serial.Serial(PORT, BAUD, timeout=0.1, write_timeout=1)
    reset_port(port)
    start = time.monotonic()
    boot = None
    first_sample = None
    seqs = []
    statuses = []
    scans = []
    sent = set()

    with LOG_PATH.open("w", encoding="utf-8", buffering=1) as log:
        try:
            while time.monotonic() - start < DURATION_S:
                elapsed = time.monotonic() - start
                for when, command in ((15, "STATUS"), (20, "SCAN"), (45, "STATUS"), (80, "STATUS")):
                    if elapsed >= when and when not in sent:
                        port.write((command + "\n").encode("ascii"))
                        log.write(f"{stamp()}\t{elapsed:.3f}\tTX\t{command}\n")
                        sent.add(when)

                raw = port.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                elapsed = time.monotonic() - start
                log.write(f"{stamp()}\t{elapsed:.3f}\tRX\t{line}\n")
                print(line, flush=True)
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if data.get("status") == "WASP Sensor Node Started":
                    boot = data
                if "uptime_s" in data and "seq" in data:
                    if first_sample is None:
                        first_sample = data
                    seqs.append(data["seq"])
                if "wifi_status" in data:
                    statuses.append(data)
                if "scan" in data:
                    scans.append(data["scan"])
        finally:
            port.close()

    seq_ok = len(seqs) >= 2 and all(b > a for a, b in zip(seqs, seqs[1:]))
    latest_status = statuses[-1] if statuses else {}
    wifi = latest_status.get("wifi", False)
    wifi_status = latest_status.get("wifi_status")
    scan_ssids = [item["ssid"] for scan in scans for item in scan]
    configured_ssid = "iPhone"
    visible = any(configured_ssid.lower() in ssid.lower() for ssid in scan_ssids)

    if not wifi:
        if wifi_status == 1:
            diagnosis = "hotspot not visible (off, 5 GHz only, or hidden)" if not visible else "visible but wrong password or no SSID-specific evidence"
        elif wifi_status in (4, 5, 6):
            diagnosis = "visible but wrong password" if visible else "hotspot not visible or connection lost"
        else:
            diagnosis = "other"
    else:
        diagnosis = "connected"

    print("=== NET CHECK SUMMARY ===")
    print(f"boot={boot}")
    print(f"first_sample={first_sample}")
    print(f"seq_increasing={seq_ok}, seq_count={len(seqs)}")
    print(f"wifi={wifi}, wifi_status={wifi_status}, ip={latest_status.get('ip')}")
    print(f"tier_values={[s.get('tier') for s in statuses]}")
    print(f"lan_ok={latest_status.get('lan_ok')}, lan_fail={latest_status.get('lan_fail')}")
    print(f"cloud_ok={latest_status.get('cloud_ok')}, cloud_fail={latest_status.get('cloud_fail')}")
    print(f"tls={latest_status.get('tls')}, free_heap_kb={latest_status.get('free_heap_kb')}, buf={latest_status.get('buf')}")
    print(f"scan_visible={visible}, diagnosis={diagnosis}")
    print(f"log={LOG_PATH}")


if __name__ == "__main__":
    main()
