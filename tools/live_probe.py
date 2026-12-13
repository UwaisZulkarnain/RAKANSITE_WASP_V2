import base64
import json
import sys
import time

import cv2
import numpy as np
import requests


BASE = "http://127.0.0.1:5000"


def main():
    ok = True
    r = requests.get(BASE + "/", timeout=5)
    page_ok = r.status_code == 200 and "grid-stack" in r.text and "camera.js" in r.text
    print("GET / ->", r.status_code, "new dashboard" if page_ok else "WRONG PAGE")
    ok &= page_ok
    r = requests.get(BASE + "/classic", timeout=5)
    classic_ok = r.status_code == 200 and "/static/classic/app.js" in r.text
    print("GET /classic ->", r.status_code, classic_ok)
    ok &= classic_ok
    r = requests.get(BASE + "/static/vendor/gridstack/gridstack-all.js", timeout=5)
    vendor_ok = r.status_code == 200 and "GridStack" in r.text
    print("gridstack served ->", vendor_ok)
    ok &= vendor_ok

    events, sizes, last = 0, [], None
    t0 = time.monotonic()
    with requests.get(BASE + "/api/cv/live", stream=True, timeout=(5, 10)) as resp:
        for line in resp.iter_lines(decode_unicode=True):
            if line and line.startswith("data: "):
                events += 1
                sizes.append(len(line))
                last = line[6:]
            if time.monotonic() - t0 > 6:
                break
    elapsed = max(0.001, time.monotonic() - t0)
    rate = events / elapsed
    print("live: events={} rate={:.1f}/s avg_kb={:.1f}".format(
        events, rate, sum(sizes) / max(1, len(sizes)) / 1024))
    ok &= rate >= 10
    if last:
        body = json.loads(last)
        img = cv2.imdecode(np.frombuffer(base64.b64decode(body["jpeg"]), np.uint8), cv2.IMREAD_COLOR)
        shape_ok = img is not None and img.shape[1] == body["w"] and img.shape[0] == body["h"]
        print("frame", None if img is None else img.shape, "persons", len(body["persons"]),
              "pose", body.get("pose"), "guidance", body["guidance"].get("code"),
              "fps", body.get("fps"), "lat_ms", body.get("lat"))
        ok &= shape_ok
        if body["persons"]:
            keys = set(body["persons"][0])
            print("person keys", sorted(keys))
            ok &= {"zones", "kp", "items", "b", "status"} <= keys
        else:
            print("no person in view (fine)")
    else:
        ok = False

    state = requests.get(BASE + "/api/state", timeout=5).json()
    lean = not any("zones" in p or "kp" in p for p in state["cv"].get("persons", []))
    print("/api/state persons lean ->", lean)
    ok &= lean

    try:
        with requests.get(BASE + "/video_feed", stream=True, timeout=(5, 5)) as r:
            chunk = next(r.iter_content(2048), b"")
        print("video_feed bytes ->", len(chunk))
        ok &= len(chunk) > 0
    except requests.RequestException as exc:
        print("video_feed ->", type(exc).__name__)
        ok = False

    print("LIVE PROBE", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
