import json
import math
import time
import urllib.request


BASE = "http://127.0.0.1:5000"
max_sensor_age = 0.0


def get_state():
    with urllib.request.urlopen(BASE + "/api/state", timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))


def observe_age(state):
    global max_sensor_age
    age = (state.get("sensor") or {}).get("age_s")
    if age is None:
        max_sensor_age = math.inf
    else:
        max_sensor_age = max(max_sensor_age, float(age))


def post_command(command):
    payload = json.dumps({"cmd": command}).encode("utf-8")
    request = urllib.request.Request(
        BASE + "/api/node/command",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("sent"):
        raise RuntimeError("{} command was not sent to the node".format(command))


def wait_for_tier(target, timeout_s):
    started = time.monotonic()
    deadline = started + timeout_s
    while time.monotonic() < deadline:
        state = get_state()
        observe_age(state)
        if (state.get("comm") or {}).get("active_tier") == target:
            return time.monotonic() - started
        time.sleep(0.5)
    return None


def main():
    global max_sensor_age
    state = get_state()
    observe_age(state)
    if (state.get("comm") or {}).get("active_tier") != "lan":
        print("LAN not active - turn hotspot on")
        return 1

    to_serial = None
    to_lan = None
    try:
        post_command("NOLAN")
        to_serial = wait_for_tier("serial", 15)
    finally:
        try:
            post_command("LAN")
            to_lan = wait_for_tier("lan", 20)
        except Exception as exc:
            print("LAN restore failed: {}".format(type(exc).__name__))

    final_state = get_state()
    observe_age(final_state)
    age_pass = max_sensor_age < 3.0
    print("MAX_SENSOR_AGE_SECONDS {}".format(
        "inf" if math.isinf(max_sensor_age) else "{:.2f}".format(max_sensor_age)
    ))
    print("MAX_SENSOR_AGE {}".format("PASS" if age_pass else "FAIL"))
    print("SECONDS_TO_SERIAL {}".format(
        "timeout" if to_serial is None else "{:.2f}".format(to_serial)
    ))
    print("SECONDS_BACK_TO_LAN {}".format(
        "timeout" if to_lan is None else "{:.2f}".format(to_lan)
    ))
    print("FINAL_ACTIVE_TIER {}".format((final_state.get("comm") or {}).get("active_tier")))
    return 0 if age_pass and to_serial is not None and to_lan is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
