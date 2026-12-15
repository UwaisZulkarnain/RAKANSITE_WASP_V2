"""Live check of the edge ML layer against the running backend and the flashed XIAO.

1. the XIAO sends the new ML fields (firmware updated)
2. SITE REPLAY on: the XIAO switches to the simulated site, its models warm up and flag the
   steam and plume events, forecasts arrive, events are logged
3. SITE REPLAY off: the XIAO goes back to real sensors

Takes about 3 minutes. Needs the backend running (python backend\\main.py) and the XIAO on LAN or USB.
Usage: .venv\\Scripts\\python.exe tools\\ml_check.py
"""
import argparse
import json
import sys
import time
import urllib.request


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_for(base, test, seconds, note):
    end = time.time() + seconds
    state = None
    while time.time() < end:
        state = get(base, "/api/state")
        if test(state):
            return state
        time.sleep(1)
    raise TimeoutError(note)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    rep = {"failures": []}
    try:
        state = wait_for(base, lambda s: "ml" in (s.get("sensor") or {}) and s["sensor"].get("ml") is not None, 30,
                         "no ML fields from the XIAO: is the new firmware flashed and sending?")
        rep["live_ml"] = {"ml": state["sensor"].get("ml"), "anom": state["sensor"].get("anom")}
        post(base, "/api/sim", {"on": True})
        state = wait_for(base, lambda s: (s.get("sensor") or {}).get("sim") == 1, 30, "XIAO did not enter SITE REPLAY")
        state = wait_for(base, lambda s: (s.get("advisory") or {}).get("ready"), 40, "models did not warm up in replay")
        rep["replay_started_at"] = state["advisory"].get("sim_time")
        rep["status"] = state["advisory"].get("status")
        if rep["status"] != "ready" or "today" not in state["advisory"]:
            rep["failures"].append("advisory has no status/today fields: restart the backend so it loads the new code")
        seen = {"anomaly": False, "heat_in5": None, "gas_in5": None, "times": []}
        end = time.time() + 120
        while time.time() < end and not seen["anomaly"]:
            adv = get(base, "/api/state").get("advisory") or {}
            seen["times"].append(adv.get("sim_time"))
            if (adv.get("anomaly") or {}).get("active"):
                seen["anomaly"] = True
            seen["heat_in5"] = (adv.get("heat") or {}).get("in5")
            seen["gas_in5"] = (adv.get("gas") or {}).get("in5")
            time.sleep(1)
        rep["replay"] = {"anomaly_seen": seen["anomaly"], "heat_in5": seen["heat_in5"], "gas_in5": seen["gas_in5"],
                         "sim_time_last": seen["times"][-1] if seen["times"] else None}
        if not seen["anomaly"]:
            rep["failures"].append("no anomaly during the replay steam/plume events")
        if seen["heat_in5"] is None or seen["gas_in5"] is None:
            rep["failures"].append("no forecasts in replay")
        alerts = get(base, "/api/state").get("alerts") or []
        rep["ml_events"] = [a.get("alert_type") for a in alerts if str(a.get("alert_type", "")).startswith("ML_")][:5]
        if not rep["ml_events"]:
            rep["failures"].append("no ML_ events logged")
    except Exception as exc:
        rep["failures"].append(str(exc))
    finally:
        try:
            post(base, "/api/sim", {"on": False})
            wait_for(base, lambda s: (s.get("sensor") or {}).get("sim") == 0, 30, "XIAO did not leave SITE REPLAY")
            rep["replay_off"] = True
        except Exception as exc:
            rep["failures"].append(f"replay off: {exc}")
    rep["result"] = "FAIL" if rep["failures"] else "PASS"
    print(json.dumps(rep, indent=2))
    sys.exit(0 if rep["result"] == "PASS" else 1)


if __name__ == "__main__":
    main()
