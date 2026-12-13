import json
import time
import urllib.request


URL = "http://127.0.0.1:5000/api/state"


def main():
    last = None
    for index in range(3):
        with urllib.request.urlopen(URL, timeout=5) as response:
            state = json.loads(response.read().decode("utf-8"))
        last = state
        cv = state.get("cv") or {}
        comm = state.get("comm") or {}
        sensor = state.get("sensor") or {}
        ppe = state.get("ppe") or {}
        print(
            "probe={} cv.online={} cv.source={} cv.model={} cv.fps={} cv.pose={} cv.guidance={} cv.timing={} cv.capture={} "
            "cv.classes={} ppe.items.boots={} comm.active_tier={} sensor.age_s={}".format(
                index + 1,
                cv.get("online"),
                cv.get("source"),
                cv.get("model"),
                cv.get("fps"),
                cv.get("pose"),
                cv.get("guidance"),
                cv.get("timing"),
                cv.get("capture"),
                sorted(cv.get("classes") or []),
                (ppe.get("items") or {}).get("boots"),
                comm.get("active_tier"),
                sensor.get("age_s"),
            )
        )
        if index < 2:
            time.sleep(5)
    cv = (last or {}).get("cv") or {}
    ppe = (last or {}).get("ppe") or {}
    passed = (
        cv.get("model") == "ppe5_yolo26s"
        and sorted(cv.get("classes") or []) == ["gloves", "goggles", "helmet", "vest"]
        and (ppe.get("items") or {}).get("boots") == "na"
        and cv.get("online") is True
        and isinstance(cv.get("fps"), (int, float))
    )
    print("CV_PROBE {}".format("PASS" if passed else "FAIL"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
