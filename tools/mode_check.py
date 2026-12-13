import json
import math
import time
import urllib.error
import urllib.request


BASE = "http://127.0.0.1:5000"
POLL_S = 0.5
MAX_SENSOR_AGE = 0.0
RESULTS = []


def get_state():
    with urllib.request.urlopen(BASE + "/api/state", timeout=4) as response:
        return json.loads(response.read().decode("utf-8"))


def observe(state):
    global MAX_SENSOR_AGE
    age = (state.get("sensor") or {}).get("age_s")
    if age is None:
        MAX_SENSOR_AGE = math.inf
    else:
        MAX_SENSOR_AGE = max(MAX_SENSOR_AGE, float(age))


def post_mode(mode, copy, channels=None):
    payload = {"mode": mode, "copy": copy}
    if channels is not None:
        payload["channels"] = channels
    request = urllib.request.Request(
        BASE + "/api/mode",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_for_mode(mode, copy, timeout_s):
    started = time.monotonic()
    deadline = started + timeout_s
    last_state = None
    while time.monotonic() < deadline:
        last_state = get_state()
        observe(last_state)
        status = last_state.get("mode") or {}
        requested = status.get("requested") or {}
        actual = status.get("actual") or {}
        copy_matches = mode in ("CLOUD", "SERIAL") or actual.get("copy") == copy
        if (
            status.get("state") == "ok"
            and requested.get("mode") == mode
            and requested.get("copy") == copy
            and actual.get("mode") == mode
            and isinstance(actual.get("mrev"), int)
            and actual["mrev"] >= requested.get("rev", math.inf)
            and copy_matches
        ):
            return time.monotonic() - started, last_state
        if status.get("state") == "failed":
            break
        time.sleep(POLL_S)
    return None, last_state


def poll_for(seconds, predicate):
    started = time.monotonic()
    deadline = started + seconds
    values = []
    while time.monotonic() < deadline:
        state = get_state()
        observe(state)
        values.append(state)
        if not predicate(state):
            return False, values
        time.sleep(POLL_S)
    return True, values


def report(step, passed, elapsed, evidence):
    elapsed_text = "n/a" if elapsed is None else "{:.2f}s".format(elapsed)
    print("{} {} time={} evidence={}".format(
        step, "PASS" if passed else "FAIL", elapsed_text, evidence
    ), flush=True)
    RESULTS.append(passed)


def mode_links(state):
    mode = state.get("mode") or {}
    return mode, mode.get("links") or {}


def main():
    try:
        initial = get_state()
        observe(initial)
        if (initial.get("comm") or {}).get("active_tier") != "lan":
            print("LAN not active")
            return 1

        post_mode("LAN", False)
        elapsed, state = wait_for_mode("LAN", False, 10)
        report("a LAN copy off", elapsed is not None, elapsed,
               (state or {}).get("mode", {}).get("actual"))

        post_mode("AUTO", True)
        elapsed, state = wait_for_mode("AUTO", True, 10)
        cloud_start = ((state or {}).get("mode") or {}).get("links", {}).get("cloud", {}).get("ok_count", 0)
        report("b AUTO copy on", elapsed is not None, elapsed,
               {"actual": (state or {}).get("mode", {}).get("actual")})
        mirror_start = time.monotonic()
        mirror_ok, mirror_states = poll_for(
            20,
            lambda value: value.get("sensor", {}).get("age_s") is not None
            and float(value["sensor"]["age_s"]) < 3,
        )
        cloud_end = ((mirror_states[-1].get("mode") or {}).get("links") or {}).get("cloud", {}).get("ok_count", cloud_start) if mirror_states else cloud_start
        report("b AUTO mirror count", mirror_ok and cloud_end > cloud_start,
               time.monotonic() - mirror_start,
               {"cloud_ok_before": cloud_start, "cloud_ok_after": cloud_end})

        post_mode("AUTO", False)
        elapsed, state = wait_for_mode("AUTO", False, 10)
        cloud_start = ((state or {}).get("mode") or {}).get("links", {}).get("cloud", {}).get("ok_count", 0)
        report("c AUTO copy off", elapsed is not None, elapsed,
               {"actual": (state or {}).get("mode", {}).get("actual")})
        stop_started = time.monotonic()
        stable, stopped_states = poll_for(
            15,
            lambda value: (
                ((value.get("mode") or {}).get("links") or {}).get("cloud", {}).get("ok_count", cloud_start)
                <= cloud_start + 1
                and value.get("sensor", {}).get("age_s") is not None
                and float(value["sensor"]["age_s"]) < 3
            ),
        )
        cloud_end = ((stopped_states[-1].get("mode") or {}).get("links") or {}).get("cloud", {}).get("ok_count", cloud_start) if stopped_states else cloud_start
        report("c cloud mirror stopped", stable and cloud_end <= cloud_start + 1,
               time.monotonic() - stop_started,
               {"cloud_ok_before": cloud_start, "cloud_ok_after": cloud_end})

        post_mode("CLOUD", False)
        elapsed, state = wait_for_mode("CLOUD", False, 10)
        cloud_start = time.monotonic()
        hold_ok, cloud_states = poll_for(
            20,
            lambda value: (
                (value.get("mode") or {}).get("actual", {}).get("mode") == "CLOUD"
                and value.get("sensor", {}).get("age_s") is not None
                and float(value["sensor"]["age_s"]) < 3
            ),
        )
        cloud_links = (cloud_states[-1].get("mode") or {}).get("links", {}) if cloud_states else {}
        cloud_lan_down = not cloud_links.get("lan", {}).get("alive", True)
        report("d CLOUD held", elapsed is not None and hold_ok and cloud_lan_down,
               elapsed, {
                   "hold_s": round(time.monotonic() - cloud_start, 2),
                   "lan_alive": cloud_links.get("lan", {}).get("alive"),
                   "max_sensor_age_s": round(MAX_SENSOR_AGE, 2) if not math.isinf(MAX_SENSOR_AGE) else "inf",
               })

        post_mode("AUTO", False, channels=["row"])
        elapsed, state = wait_for_mode("AUTO", False, 30)
        report("e AUTO via row only", elapsed is not None, elapsed,
               (state or {}).get("mode", {}).get("actual"))

        post_mode("SERIAL", False)
        elapsed, state = wait_for_mode("SERIAL", False, 10)
        serial_states = []
        lan_down = False
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            current = get_state()
            observe(current)
            serial_states.append(current)
            links = (current.get("mode") or {}).get("links") or {}
            if not links.get("lan", {}).get("alive", True):
                lan_down = True
                break
            time.sleep(POLL_S)
        serial_age_ok = all(
            item.get("sensor", {}).get("age_s") is not None
            and float(item["sensor"]["age_s"]) < 3 for item in serial_states
        )
        report("f SERIAL", elapsed is not None and lan_down and serial_age_ok, elapsed,
               {"lan_down": lan_down, "max_sensor_age_s": round(MAX_SENSOR_AGE, 2) if not math.isinf(MAX_SENSOR_AGE) else "inf"})

        post_mode("AUTO", False)
        elapsed, state = wait_for_mode("AUTO", False, 30)
        lan_started = time.monotonic()
        lan_back = False
        last_state = state
        deadline = lan_started + 30
        while time.monotonic() < deadline:
            last_state = get_state()
            observe(last_state)
            links = (last_state.get("mode") or {}).get("links") or {}
            if links.get("lan", {}).get("alive"):
                lan_back = True
                break
            time.sleep(POLL_S)
        report("g AUTO and LAN restored", elapsed is not None and lan_back,
               time.monotonic() - lan_started,
               {"actual": (last_state or {}).get("mode", {}).get("actual"), "lan_alive": lan_back})
    finally:
        try:
            post_mode("AUTO", False)
            restore_elapsed, restore_state = wait_for_mode("AUTO", False, 30)
            report("restore AUTO copy off", restore_elapsed is not None, restore_elapsed,
                   (restore_state or {}).get("mode", {}).get("actual"))
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            report("restore AUTO copy off", False, None, type(exc).__name__)

    max_age = "inf" if math.isinf(MAX_SENSOR_AGE) else "{:.2f}".format(MAX_SENSOR_AGE)
    print("MAX_SENSOR_AGE_SECONDS {}".format(max_age))
    print("MODE_CHECK_SUMMARY {}/{} PASS".format(sum(RESULTS), len(RESULTS)))
    return 0 if all(RESULTS) and MAX_SENSOR_AGE < 3 else 1


if __name__ == "__main__":
    raise SystemExit(main())
