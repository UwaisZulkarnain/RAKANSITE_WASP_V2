import re
import sys
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "firmware" / "xiao_sensor_node" / "src" / "secrets.h"
NAMES = ["WIFI_SSID", "WIFI_PASS", "WIFI_SSID_2", "WIFI_PASS_2", "WIFI_SSID_3", "WIFI_PASS_3", "SETUP_AP_PASS", "LAN_INGEST_URL"]


def read_defines(path=PATH):
    text = path.read_text(encoding="utf-8", errors="ignore")
    return {m.group(1): m.group(2) for m in re.finditer(r'#define\s+(\w+)\s+"([^"]*)"', text)}


def main():
    if not PATH.exists():
        print("secrets.h missing")
        sys.exit(1)
    values = read_defines()
    for name in NAMES:
        value = values.get(name)
        trailing = bool(value) and value != value.strip()
        print(f"{name}: defined={value is not None} non_empty={bool(value)} edge_spaces={trailing}")
    print("setup_page_enabled:", len(values.get("SETUP_AP_PASS") or "") >= 8)


if __name__ == "__main__":
    main()
