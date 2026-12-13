import json
import time
import urllib.request


URL = "http://127.0.0.1:5000/api/state"


def main():
    for index in range(2):
        with urllib.request.urlopen(URL, timeout=5) as response:
            state = json.loads(response.read().decode("utf-8"))
        serial = (state.get("comm", {}).get("sources", {}).get("serial") or {})
        print(
            "probe={} serial.rx_count={} serial.last_error={} serial.alive={}".format(
                index + 1,
                serial.get("rx_count"),
                serial.get("last_error"),
                serial.get("alive"),
            )
        )
        if index == 0:
            time.sleep(3)


if __name__ == "__main__":
    main()
