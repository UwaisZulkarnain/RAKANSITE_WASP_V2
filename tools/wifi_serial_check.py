import json
import sys
import time

import serial

from secrets_presence import read_defines

PORT, BAUD = "COM10", 115200
TEST_SSID, TEST_PASS = "WASP-TEST-NET", "testpass123"


class Link:
    def __init__(self):
        self.port = serial.Serial(PORT, BAUD, timeout=0.2)
        self.raw = []

    def send(self, line):
        self.port.write((line + "\n").encode("utf-8"))
        self.port.flush()

    def read_for(self, seconds, predicate=None):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            line = self.port.readline().decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            self.raw.append(line)
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if predicate is not None and isinstance(value, dict) and predicate(value):
                return value
        return None


def main():
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'} {name} {detail}".rstrip())

    link = Link()
    time.sleep(2)
    sample = link.read_for(8, lambda v: "seq" in v and "boot_id" in v)
    check("sample carries wifi fields", sample and all(k in sample for k in ("ssid", "wst", "lap", "lapsrc", "roam", "wsw", "portal")),
          f"wst={(sample or {}).get('wst')} lapsrc={(sample or {}).get('lapsrc')}")
    link.send("WIFI")
    status = link.read_for(6, lambda v: "wifi_status" in v)
    st = (status or {}).get("wifi_status", {})
    check("WIFI status", status, f"state={st.get('state')} saved={len(st.get('saved', []))} roam={st.get('roam')} setup_page={st.get('portal_ok')} up_stack={st.get('up_stack')}")
    check("saved list carries no passwords", status and all(set(s) <= {"ssid", "src", "rssi"} for s in st.get("saved", [])))
    check("uploader stack headroom > 1 KB", isinstance(st.get("up_stack"), int) and st["up_stack"] > 1024)
    roam_before = st.get("roam", True)
    link.send("ROAM OFF")
    ack = link.read_for(5, lambda v: v.get("wifi_ack") == "roam")
    check("ROAM OFF ack", ack and ack.get("reason") == "off")
    link.send("ROAM ON" if roam_before else "ROAM OFF")
    check("roam restored", link.read_for(5, lambda v: v.get("wifi_ack") == "roam"))
    link.send("SCAN")
    scan = link.read_for(15, lambda v: "scan" in v)
    check("SCAN result", scan, f"networks={len((scan or {}).get('scan', []))}")
    link.send(f"WIFIADD {TEST_SSID}|{TEST_PASS}")
    ack = link.read_for(5, lambda v: v.get("wifi_ack") == "add")
    check("WIFIADD ack", ack and ack.get("ok") is True)
    link.send("WIFI")
    status = link.read_for(6, lambda v: "wifi_status" in v)
    names = [s.get("ssid") for s in (status or {}).get("wifi_status", {}).get("saved", [])]
    check("test network saved", TEST_SSID in names)
    link.send(f"WIFIDEL {TEST_SSID}")
    ack = link.read_for(5, lambda v: v.get("wifi_ack") == "delete")
    check("WIFIDEL ack", ack and ack.get("ok") is True)
    link.send("WIFI")
    status = link.read_for(6, lambda v: "wifi_status" in v)
    names = [s.get("ssid") for s in (status or {}).get("wifi_status", {}).get("saved", [])]
    check("test network removed", TEST_SSID not in names)
    link.read_for(4)
    secrets = read_defines()
    sensitive = [v for k, v in secrets.items() if ("PASS" in k or "KEY" in k or "TOKEN" in k) and len(v) >= 6] + [TEST_PASS]
    joined = "\n".join(link.raw)
    check("no secret or password in serial output", not any(s in joined for s in sensitive), f"values_checked={len(sensitive)}")
    link.port.close()
    print("WIFI SERIAL CHECK", "PASS" if all(results) else "FAIL")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
