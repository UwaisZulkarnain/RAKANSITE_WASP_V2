import json
import time
import urllib.request


URL = "http://127.0.0.1:5000/api/state"


def main():
    for index in range(3):
        with urllib.request.urlopen(URL, timeout=5) as response:
            state = json.loads(response.read().decode("utf-8"))
        comm = state.get("comm", {})
        print(
            "probe={} comm.last_sample.seq={} comm.active_tier={} "
            "comm.sources.lan.rx_count={} sensor.seq={} sensor.age_s={}".format(
                index + 1,
                (comm.get("last_sample") or {}).get("seq"),
                comm.get("active_tier"),
                (comm.get("sources", {}).get("lan") or {}).get("rx_count"),
                (state.get("sensor") or {}).get("seq"),
                (state.get("sensor") or {}).get("age_s"),
            )
        )
        if index < 2:
            time.sleep(3)


if __name__ == "__main__":
    main()
