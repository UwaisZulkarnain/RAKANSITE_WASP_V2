"""Download the skin fonts (OFL, from the Fontsource npm packages) into the dashboard fonts folder.

Usage: .venv\\Scripts\\python.exe tools\\fetch_fonts.py
"""
import argparse
import base64
import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

PACKAGES = {
    "ibm-plex-sans": ("5.3.1", "sha512-hoPG0UApEs3Ih291ylTaf0nRsX8XJOC6xixDJrjyycEUtsNaEG7u4d2YSljBtxfeMtyBJYITGZXq2ssa1J4nQA==", [400, 500, 600, 700]),
    "ibm-plex-mono": ("5.3.2", "sha512-FTiS2Eikv25AeMo5qslJhEAV4VWzREQE37VzgXCd3ekccNCGaegEhJdj+rPTvAIxNbshImF1GzOcLFQR9d6T/w==", [500, 600]),
    "space-grotesk": ("5.3.1", "sha512-z5zh+8Ik923J2wJy51NxiDVcGEV5PAkYCXKJ4PMle6m6A6p4nIYKdTcN+MWxxRvsQG25/8Cg3FzY7gn0V9Xsnw==", [400, 500, 700]),
    "jetbrains-mono": ("5.3.1", "sha512-3OfoLKmS/+uhTMWUhJRlrzkw/1L0fFQ76nMa6KEa4XooF2vI1h8kFIf2G7LOt9GMiYnXWHBfFKwDjrpjqy/5bQ==", [500, 700]),
    "barlow-condensed": ("5.3.1", "sha512-SEowCWoitdlMlYn4zSME7DcmpLwU5KFOnoyetqwJ7FowreqvUlBVIF1vD4csKU8zEcRMOlcE8yBmf0nuJKXBrg==", [400, 500, 600, 700]),
    "oswald": ("5.3.1", "sha512-O361rZh0GFNCui7R9o8i2meojQS0u5INNqZdSk5hQ0lRRmoz5Ua4Q8qu2Bl2F97R7rz7oupTsQPeUW4rEwFPSw==", [400, 500, 600]),
}
# Extra .woff (zlib, no brotli needed) so make_brand_assets.py can build a TTF for the PDF.
EXTRA_WOFF = [("jetbrains-mono", 500)]


def fetch(pkg, version, integrity):
    url = f"https://registry.npmjs.org/@fontsource/{pkg}/-/{pkg}-{version}.tgz"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    algo, want = integrity.split("-", 1)
    got = base64.b64encode(hashlib.new(algo, data).digest()).decode()
    if got != want:
        raise SystemExit(f"{pkg}: integrity mismatch, refusing to use it")
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    root = Path(ap.parse_args().root)
    out = root / "backend" / "wasp" / "web" / "static" / "fonts"
    lic = out / "licenses"
    lic.mkdir(parents=True, exist_ok=True)

    total = 0
    for pkg, (version, integrity, weights) in PACKAGES.items():
        data = fetch(pkg, version, integrity)
        wanted = {f"package/files/{pkg}-latin-{w}-normal.woff2" for w in weights}
        wanted |= {f"package/files/{p}-latin-{w}-normal.woff" for p, w in EXTRA_WOFF if p == pkg}
        found = set()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for m in tar.getmembers():
                if not m.isfile():
                    continue
                if m.name in wanted:
                    blob = tar.extractfile(m).read()
                    magic = blob[:4]
                    if magic not in (b"wOF2", b"wOFF") or len(blob) < 4000:
                        raise SystemExit(f"{m.name}: not a valid web font")
                    (out / Path(m.name).name).write_bytes(blob)
                    found.add(m.name)
                    total += 1
                elif m.name == "package/LICENSE":
                    (lic / f"{pkg}-LICENSE.txt").write_bytes(tar.extractfile(m).read())
        missing = wanted - found
        if missing:
            raise SystemExit(f"{pkg}: missing {sorted(missing)}")
        print(f"{pkg} {version}: {len(found)} files")
    print(f"OK {total} font files in {out}")


if __name__ == "__main__":
    main()
