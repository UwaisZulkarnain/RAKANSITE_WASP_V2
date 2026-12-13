import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_env_values(path):
    values = set()
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip("\"'")
        if value:
            values.add((key.strip(), value))
    return values


def load_secret_header_values(path):
    values = set()
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        for name in ("WIFI_SSID", "WIFI_PASS", "SUPABASE_PUBLISHABLE_KEY", "LAN_INGEST_TOKEN"):
            marker = "#define " + name + " "
            if marker in line:
                value = line.split(marker, 1)[1].strip().strip('"')
                if value:
                    values.add((name, value))
    return values


def main():
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    )
    files = [ROOT / line for line in result.stdout.splitlines() if line]
    env_values = load_env_values(ROOT / ".env")
    env_values |= load_secret_header_values(
        ROOT / "firmware" / "xiao_sensor_node" / "src" / "secrets.h"
    )
    patterns = [
        (r"\bsb_secret_[A-Za-z0-9_-]{20,}", "sb_secret"),
        (r"\bsb_publishable_[A-Za-z0-9_-]{20,}", "sb_publishable"),
        (r"\bgsk_[A-Za-z0-9_-]{20,}", "gsk"),
        ("eyJhbGci", "jwt_prefix"),
        ("-----BEGIN", "private_key"),
        ("password=", "password_assignment"),
    ]
    hits = 0
    for path in files:
        if not path.is_file():
            continue
        if path.name == "secret_scan.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for line_number, line in enumerate(text.splitlines(), 1):
            lower = line.lower()
            for needle, pattern_name in patterns:
                if isinstance(needle, str) and needle.startswith(("\\b", "\b")):
                    if re.search(needle, line, flags=re.IGNORECASE):
                        print("{}:{}:{}".format(path.relative_to(ROOT), line_number, pattern_name))
                        hits += 1
                elif isinstance(needle, str) and needle.lower() in lower:
                    print("{}:{}:{}".format(path.relative_to(ROOT), line_number, pattern_name))
                    hits += 1
            for name, value in env_values:
                if value and value in line:
                    print("{}:{}:{}".format(path.relative_to(ROOT), line_number, name))
                    hits += 1
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
