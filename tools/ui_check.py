"""Dashboard UI check with a real browser (Playwright driving the installed Edge).

Takes a screenshot of every skin, collects console errors and failed requests, checks the skin
fonts loaded, and measures CV FPS with the live page open (FX on vs FX off).

Usage (backend running): .venv\\Scripts\\python.exe tools\\ui_check.py
Screenshots go to data\\ui_check\\ (gitignored).
"""
import argparse
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

THEMES = [f"{s}-{m}" for s in ("site", "steel", "carbon", "field") for m in ("dark", "light")]
FONT_PROBE = {
    "site": '400 12px "Saira Stencil One"',
    "steel": '600 12px "IBM Plex Sans"',
    "carbon": '700 12px "Space Grotesk"',
    "field": '500 14px "Oswald"',
}
EXTRA = [("site-dark-fit", "?theme=site-dark&camfit=fit"), ("site-dark-fxoff", "?theme=site-dark&fx=off"),
         ("site-dark-camera-layout", "?theme=site-dark&layout=camera")]


def find_fps(obj, path=""):
    """First numeric 'fps' value in /api/state, preferring camera/cv branches."""
    hits = []

    def walk(o, p):
        if isinstance(o, dict):
            for k, v in o.items():
                kp = f"{p}.{k}"
                if k.lower() in ("fps", "cv_fps", "camera_fps") and isinstance(v, (int, float)) and not isinstance(v, bool):
                    hits.append((0 if ("cv" in kp or "cam" in kp) else 1, kp, float(v)))
                walk(v, kp)
        elif isinstance(o, list):
            for i, v in enumerate(o[:5]):
                walk(v, f"{p}[{i}]")

    walk(obj, path)
    hits.sort()
    return (hits[0][1], hits[0][2]) if hits else (None, None)


def sample_fps(base, seconds):
    vals, key = [], None
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{base}/api/state", timeout=3) as r:
                key, fps = find_fps(json.loads(r.read().decode("utf-8")))
            if fps is not None and fps > 0:
                vals.append(fps)
        except Exception:
            pass
        time.sleep(1)
    return key, (statistics.median(vals) if vals else None), len(vals)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    ap.add_argument("--page", default="/")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "ui_check"))
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--browser-exe", default=None)
    ap.add_argument("--wait", type=float, default=6.0)
    ap.add_argument("--fps-seconds", type=float, default=20.0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    url = a.base + a.page

    report = {"console_errors": [], "bad_requests": [], "fonts": {}, "shots": []}
    key, fps_idle, n = sample_fps(a.base, a.fps_seconds / 2)
    report["fps_key"] = key
    report["fps_no_browser"] = fps_idle

    with sync_playwright() as p:
        launch = {"headless": True}
        if a.browser_exe:
            launch["executable_path"] = a.browser_exe
        else:
            launch["channel"] = a.channel
        browser = p.chromium.launch(**launch)
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page = ctx.new_page()
        def on_console(m):
            if m.type == "error" and "favicon.ico" not in (m.location or {}).get("url", ""):
                report["console_errors"].append(f"{page.url}: {m.text}")

        page.on("console", on_console)
        page.on("pageerror", lambda e: report["console_errors"].append(f"{page.url}: {e}"))
        page.on("response", lambda r: r.status >= 400 and report["bad_requests"].append(f"{r.status} {r.url}"))

        for theme in THEMES:
            page.goto(f"{url}?theme={theme}", wait_until="domcontentloaded")
            page.wait_for_timeout(int(a.wait * 1000))
            skin = theme.split("-")[0]
            report["fonts"][theme] = page.evaluate(
                "async (f) => { await document.fonts.ready; return document.fonts.check(f); }", FONT_PROBE[skin])
            shot = out / f"{theme}.png"
            page.screenshot(path=str(shot))
            report["shots"].append(shot.name)

        for name, query in EXTRA:
            page.goto(url + query, wait_until="domcontentloaded")
            page.wait_for_timeout(int(a.wait * 1000))
            shot = out / f"{name}.png"
            page.screenshot(path=str(shot))
            report["shots"].append(shot.name)

        page.goto(f"{url}?theme=site-dark", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        _, report["fps_fx_on"], _ = sample_fps(a.base, a.fps_seconds)
        page.goto(f"{url}?theme=site-dark&fx=off", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        _, report["fps_fx_off"], _ = sample_fps(a.base, a.fps_seconds)
        browser.close()

    ok = True
    if report["console_errors"]:
        ok = False
    if any("/favicon.ico" not in b for b in report["bad_requests"]):
        ok = False
    if not all(report["fonts"].values()):
        ok = False
    on, off = report.get("fps_fx_on"), report.get("fps_fx_off")
    if on is not None and off is not None and on < 0.9 * off:
        ok = False
    report["result"] = "PASS" if ok else "FAIL"
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
