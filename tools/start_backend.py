import os
import subprocess
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
MAIN = ROOT / "backend" / "main.py"
LOG = ROOT / "data" / "logs" / "run_stdout.log"


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["WASP_SERIAL_PORT"] = "COM10"
    with LOG.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [str(PYTHON), str(MAIN)],
            cwd=str(ROOT),
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    time.sleep(15)
    if process.poll() is not None:
        raise SystemExit("backend exited during startup; inspect data/logs/run_stdout.log")
    print("backend_pid={} startup_wait_s=15".format(process.pid))


if __name__ == "__main__":
    main()
