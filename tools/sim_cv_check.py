import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
MAIN = ROOT / "backend" / "main.py"
SIM_DB = ROOT / "data" / "wasp_sim.db"
REAL_DB = ROOT / "data" / "wasp.db"
URL = "http://127.0.0.1:5001/api/state"


def risk_high_count(path):
    if not path.exists():
        return 0
    with sqlite3.connect(str(path), timeout=5) as conn:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alerts'"
        ).fetchone()
        if not table:
            return 0
        return conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE alert_type='RISK_HIGH'"
        ).fetchone()[0]


def state_or_none():
    try:
        with urllib.request.urlopen(URL, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, TimeoutError):
        return None


def main():
    env = os.environ.copy()
    env.update({
        "WASP_SIMULATE_CV": "1",
        "WASP_PORT": "5001",
        "WASP_SERIAL_PORT": "COM99",
        "WASP_TTS": "0",
    })
    sim_before = risk_high_count(SIM_DB)
    real_before = risk_high_count(REAL_DB)
    log_path = ROOT / "data" / "logs" / "sim_stdout.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    process = None
    try:
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [str(PYTHON), str(MAIN)],
                cwd=str(ROOT),
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 90
        state = None
        while time.monotonic() < deadline and process.poll() is None:
            state = state_or_none()
            if state is not None:
                break
            time.sleep(1)
        if state is None:
            raise RuntimeError("simulated backend did not become ready")

        risks = []
        end = time.monotonic() + 25
        while time.monotonic() < end:
            state = state_or_none()
            if state is None:
                raise RuntimeError("simulated backend stopped responding")
            risk = ((state.get("decision") or {}).get("vision") or {}).get("risk")
            if risk is not None:
                risks.append(risk)
            print("vision.risk={}".format(risk))
            time.sleep(min(2, max(0, end - time.monotonic())))
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    sim_after = risk_high_count(SIM_DB)
    real_after = risk_high_count(REAL_DB)
    includes_both = "LOW" in risks and "HIGH" in risks
    isolated = sim_after > sim_before and real_after == real_before
    print("VISION_SEQUENCE {}".format(",".join(risks)))
    print("RISK_HIGH_SIM_DB {}".format("PASS" if sim_after > sim_before else "FAIL"))
    print("REAL_DB_UNCHANGED {}".format("PASS" if real_after == real_before else "FAIL"))
    print("SIMULATION_RESULT {}".format("PASS" if includes_both and isolated else "FAIL"))
    if not includes_both or not isolated:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
