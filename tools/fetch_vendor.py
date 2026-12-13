import json
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "backend" / "wasp" / "web" / "static" / "vendor" / "gridstack"


def get_json(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def get_bytes(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def main():
    version = None
    try:
        version = get_json("https://data.jsdelivr.com/v1/packages/npm/gridstack/resolved?specifier=12")["version"]
    except Exception:
        try:
            version = get_json("https://data.jsdelivr.com/v1/packages/npm/gridstack/resolved?specifier=latest")["version"]
        except Exception as exc:
            raise SystemExit("failed to resolve gridstack version: {}".format(exc))

    OUT.mkdir(parents=True, exist_ok=True)
    base = "https://cdn.jsdelivr.net/npm/gridstack@{}/".format(version)
    js = get_bytes(base + "dist/gridstack-all.js")
    css = get_bytes(base + "dist/gridstack.min.css")
    license_text = get_bytes(base + "LICENSE")

    if len(js) < 50000 or b"GridStack" not in js:
        raise SystemExit("gridstack-all.js failed size/content validation")
    (OUT / "gridstack-all.js").write_bytes(js)
    (OUT / "gridstack.min.css").write_bytes(css)
    (OUT / "LICENSE").write_bytes(license_text)
    (OUT / "VERSION.txt").write_text(version + "\n", encoding="utf-8")
    print("gridstack={} js={} css={} license={}".format(
        version, len(js), len(css), len(license_text)))


if __name__ == "__main__":
    main()
