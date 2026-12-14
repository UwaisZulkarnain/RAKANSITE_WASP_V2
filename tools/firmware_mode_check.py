import json
import time

import serial


PORT = "COM10"
BAUD = 115200


def read_json(port, timeout=1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = port.readline().decode("utf-8", errors="ignore").strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def send_line(port, value):
    port.write((value + "\n").encode("ascii"))
    port.flush()


def wait_ack(port, expected_mode, timeout=5):
    deadline = time.monotonic() + timeout
    evidence = []
    while time.monotonic() < deadline:
        value = read_json(port, min(1, deadline - time.monotonic()))
        if value is None:
            continue
        if "mode_ack" in value or "mode_nack" in value:
            evidence.append(value)
        if value.get("mode_ack") == expected_mode and value.get("src") == "serial":
            return value, evidence
        if "mode_nack" in value:
            return None, evidence
    return None, evidence


def set_mode(port, command, expected_mode):
    send_line(port, command)
    ack, evidence = wait_ack(port, expected_mode)
    return ack, evidence


def collect_samples(port, expected_mode, count, timeout):
    deadline = time.monotonic() + timeout
    samples = []
    while time.monotonic() < deadline and len(samples) < count:
        value = read_json(port, min(1, deadline - time.monotonic()))
        if value is None or "mode" not in value or "seq" not in value:
            continue
        samples.append({"seq": value.get("seq"), "mode": value.get("mode"), "copy": value.get("copy")})
        if value.get("mode") != expected_mode:
            break
    return samples, len(samples) == count and all(
        sample["mode"] == expected_mode for sample in samples
    )


def wait_wifi(port, expected, timeout):
    deadline = time.monotonic() + timeout
    evidence = []
    while time.monotonic() < deadline:
        send_line(port, "STATUS")
        value = read_json(port, min(1, deadline - time.monotonic()))
        if value is None or "wifi" not in value:
            continue
        evidence.append(value.get("wifi"))
        if value.get("wifi") is expected:
            return True, evidence
        time.sleep(0.25)
    return False, evidence


def report(name, passed, evidence):
    print("{} {} {}".format(name, "PASS" if passed else "FAIL", evidence))


def main():
    BASE = int(time.time()) - 1_765_000_000
    print("BASE", BASE)
    results = []
    with serial.Serial(PORT, BAUD, timeout=0.25) as port:
        time.sleep(2)
        port.reset_input_buffer()
        try:
            ack, seen = set_mode(port, f"MODE CLOUD 0 {BASE + 5}", "CLOUD")
            samples, stable = collect_samples(port, "CLOUD", 5, 14)
            passed = ack is not None and stable
            results.append(passed)
            report("a MODE CLOUD 0 BASE+5", passed, {"ack": ack or seen, "samples": samples})

            ack, seen = set_mode(port, "MODE AUTO 0 0", "AUTO")
            reset_ok = ack is not None
            ack_nolan, nolan_seen = set_mode(port, "NOLAN", "CLOUD")
            samples, stable = collect_samples(port, "CLOUD", 5, 14)
            passed = reset_ok and ack_nolan is not None and stable
            results.append(passed)
            report("b NOLAN holds CLOUD", passed, {
                "auto_ack": ack or seen, "nolan_ack": ack_nolan or nolan_seen, "samples": samples
            })

            ack, seen = set_mode(port, "LAN", "AUTO")
            passed = ack is not None
            results.append(passed)
            report("c LAN maps to AUTO", passed, ack or seen)

            ack, seen = set_mode(port, "MODE LAN 1 0", "LAN")
            samples, stable = collect_samples(port, "LAN", 1, 4)
            passed = ack is not None and stable and samples[0]["copy"] == 1
            results.append(passed)
            report("d MODE LAN copy=1", passed, {"ack": ack or seen, "samples": samples})

            ack, seen = set_mode(port, "MODE SERIAL 0 0", "SERIAL")
            wifi_off, off_evidence = wait_wifi(port, False, 5)
            passed = ack is not None and wifi_off
            results.append(passed)
            report("e SERIAL disables Wi-Fi", passed, {
                "ack": ack or seen, "wifi_status": off_evidence
            })

            ack, seen = set_mode(port, "MODE AUTO 0 0", "AUTO")
            wifi_on, on_evidence = wait_wifi(port, True, 20)
            passed = ack is not None and wifi_on
            results.append(passed)
            report("f AUTO restores Wi-Fi", passed, {
                "ack": ack or seen, "wifi_status": on_evidence
            })

            for char in "STATUS\n":
                port.write(char.encode("ascii"))
                port.flush()
                time.sleep(0.3)
            status = None
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                value = read_json(port, 1)
                if value and "wifi" in value and "samples" in value:
                    status = value
                    break
            passed = status is not None
            results.append(passed)
            safe_status = None
            if status is not None:
                safe_status = {key: value for key, value in status.items() if key != "ssid"}
                safe_status["ssid_set"] = bool(status.get("ssid"))
            report("g slow STATUS line", passed, safe_status or "no status response")
        finally:
            ack, evidence = set_mode(port, f"MODE AUTO 0 {BASE + 6}", "AUTO")
            report("restore AUTO copy=0", ack is not None, ack or evidence)

    print("SUMMARY {}/{} PASS".format(sum(results), len(results)))
    if not all(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
