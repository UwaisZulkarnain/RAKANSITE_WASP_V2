"""
Build the WASP 5-class PPE dataset (YOLO format) from several public datasets.

Final classes (ids 0-3 match the old cv_final.pt, id 4 was boots and is now gloves):
    0 person   1 helmet   2 vest   3 goggles (spec)   4 gloves

Sources (pass only the ones you have):
    --cppe  Ultralytics Construction-PPE root(s) (has data.yaml, images/{train,val[,test]}, labels/...)
            Give both versions to use both: June 2026 (1,416 images) and Nov 2026 (1,000 images).
            Classes are matched by NAME from each data.yaml, because the two versions use
            different class ids. With no test split, val is split 50/50 into val and test.
    --sh17  SH17 root                           (has images/, labels/, train_files.txt, val_files.txt)
    --css   Kaggle "css-data" root              (has {train,valid,test}/{images,labels})
            css-data has NO gloves/goggles labels: its gloves/glasses look like background
            to the model, so it is off by default in the notebook.
    --own   Your own photos, labelled in the 5-class order above
            (flat images/ + labels/, split 80/10/10 automatically)

Every image is EXIF-rotated (same as Ultralytics/OpenCV read it) and shrunk so its
longest side is at most --max-side. YOLO labels are normalised, so they stay valid.

Usage:
    python build_ppe5_dataset.py --cppe /data/construction-ppe --sh17 /data/sh17 --out /data/ppe5
    python build_ppe5_dataset.py --selftest
"""

import argparse
import hashlib
import math
import os
import shutil
import tempfile
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import yaml
from PIL import Image, ImageOps

CLASSES = ["person", "helmet", "vest", "goggles", "gloves"]

# source class id -> final class id. Anything not listed is dropped (boots, no_*, ears, ...).
MAPS = {
    # SH17: 0 person 8 glasses 9 gloves 10 helmet 16 safety-vest (others are body parts/tools)
    "sh17": {0: 0, 10: 1, 16: 2, 8: 3, 9: 4},
    # css-data: 0 Hardhat 5 Person 7 Safety Vest (no gloves, no goggles)
    "css": {5: 0, 0: 1, 7: 2},
    # your own labels are already in the final order
    "own": {i: i for i in range(len(CLASSES))},
}

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def _bucket(name, val_pct, test_pct):
    """Deterministic split from the file name, so reruns give the same split."""
    h = int(hashlib.md5(name.encode()).hexdigest(), 16) % 100
    return "test" if h < test_pct else "val" if h < test_pct + val_pct else "train"


def _label_for(img, labels_dir):
    return Path(labels_dir) / (img.stem + ".txt")


def cppe_map(root):
    """Construction-PPE class ids changed between versions (Person is 6 in June 2026, 5 in Nov 2026)."""
    names = yaml.safe_load((Path(root) / "data.yaml").read_text(encoding="utf-8"))["names"]
    names = names.items() if isinstance(names, dict) else enumerate(names)
    mapping = {int(i): CLASSES.index(n.lower()) for i, n in names if n.lower() in CLASSES}
    assert len(set(mapping.values())) == len(CLASSES), f"{root}/data.yaml misses a class: {mapping}"
    return mapping


def find_cppe(root, prefix="cppe"):
    root = Path(root)
    mapping = cppe_map(root)
    has_test = any((root / "images" / "test").glob("*"))
    for split in ("train", "val", "test"):
        for img in sorted((root / "images" / split).glob("*")):
            if img.suffix.lower() in IMG_EXT:
                out_split = split if has_test or split != "val" else _bucket(img.name, 50, 50)
                yield prefix, mapping, out_split, img, _label_for(img, root / "labels" / split)


def find_sh17(root):
    # The authors' train/val lists; their val is split 50/50 into our val and test.
    root = Path(root)
    lists = {}
    for kind in ("train", "val"):
        txt = root / f"{kind}_files.txt"
        lists[kind] = [Path(line.strip()).name for line in txt.read_text().splitlines() if line.strip()]
    for kind, names in lists.items():
        for name in names:
            img = root / "images" / name
            if not img.exists():
                continue
            split = "train" if kind == "train" else ("test" if _bucket(name, 50, 50) == "test" else "val")
            yield "sh17", MAPS["sh17"], split, img, _label_for(img, root / "labels")


def find_css(root):
    root = Path(root)
    for src_split, split in (("train", "train"), ("valid", "val"), ("test", "test")):
        for img in sorted((root / src_split / "images").glob("*")):
            if img.suffix.lower() in IMG_EXT:
                yield "css", MAPS["css"], split, img, _label_for(img, root / src_split / "labels")


def find_own(root):
    root = Path(root)
    for img in sorted((root / "images").glob("*")):
        if img.suffix.lower() in IMG_EXT:
            yield "own", MAPS["own"], _bucket(img.name, 10, 10), img, _label_for(img, root / "labels")


def remap_lines(text, mapping):
    """Map one YOLO label file to the final classes. Polygons become boxes."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        cls = int(float(parts[0]))
        if cls not in mapping:
            continue
        nums = [float(v) for v in parts[1:]]
        if len(nums) == 4:
            x, y, w, h = nums
        else:  # polygon x1 y1 x2 y2 ... -> bounding box
            xs, ys = nums[0::2], nums[1::2]
            x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            w, h = max(xs) - min(xs), max(ys) - min(ys)
        if w <= 0 or h <= 0:
            continue
        out.append(f"{mapping[cls]} {x:.6f} {y:.6f} {w:.6f} {h:.6f}")
    return out


def _process(job):
    source, mapping, split, img, label, out, max_side = job
    stem = f"{source}_{img.stem}"
    dst_img = Path(out) / split / "images" / f"{stem}.jpg"
    dst_lbl = Path(out) / split / "labels" / f"{stem}.txt"
    lines = remap_lines(label.read_text(), mapping) if label.exists() else []
    try:
        with Image.open(img) as im:
            scale = max_side / max(im.size)
            if scale < 1:  # JPEG fast path: decode big SH17 photos at reduced size
                im.draft("RGB", (math.ceil(im.width * scale), math.ceil(im.height * scale)))
            im = ImageOps.exif_transpose(im).convert("RGB")
            if max(im.size) > max_side:
                im.thumbnail((max_side, max_side), Image.LANCZOS)
            im.save(dst_img, quality=92)
    except Exception as e:  # skip unreadable images instead of killing the whole build
        return split, None, f"{img}: {e}"
    dst_lbl.write_text("\n".join(lines) + ("\n" if lines else ""))
    return split, [int(l.split()[0]) for l in lines], None


def build(out, cppe=None, sh17=None, css=None, own=None, max_side=1280, workers=None):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    for split in ("train", "val", "test"):
        (out / split / "images").mkdir(parents=True)
        (out / split / "labels").mkdir(parents=True)

    cppe = [cppe] if isinstance(cppe, (str, Path)) else (cppe or [])
    found = [j for i, root in enumerate(cppe) for j in find_cppe(root, f"cppe{i}")]
    for finder, root in ((find_sh17, sh17), (find_css, css), (find_own, own)):
        if root:
            found += list(finder(root))
    jobs = [(*j, str(out), max_side) for j in found]
    if not jobs:
        raise SystemExit("No images found. Check the dataset paths.")

    counts = {s: Counter() for s in ("train", "val", "test")}
    images = Counter()
    errors = []
    workers = workers or os.cpu_count()
    print(f"Processing {len(jobs)} images with {workers} workers...", flush=True)
    with Pool(workers) as pool:
        for done, (split, classes, err) in enumerate(pool.imap_unordered(_process, jobs, chunksize=16), 1):
            if done % 500 == 0 or done == len(jobs):
                print(f"  {done}/{len(jobs)} images done", flush=True)
            if err:
                errors.append(err)
                continue
            images[split] += 1
            counts[split].update(classes)

    yaml = out / "data.yaml"
    yaml.write_text(
        f"path: {out.as_posix()}\ntrain: train/images\nval: val/images\ntest: test/images\n"
        f"nc: {len(CLASSES)}\nnames: {CLASSES}\n"
    )

    print(f"\nDataset written to {out}")
    print(f"{'split':<6}{'images':>8}" + "".join(f"{c:>9}" for c in CLASSES))
    for split in ("train", "val", "test"):
        print(f"{split:<6}{images[split]:>8}" + "".join(f"{counts[split][i]:>9}" for i in range(len(CLASSES))))
    if errors:
        print(f"\nSkipped {len(errors)} unreadable images, e.g. {errors[0]}")
    return yaml, images, counts


def _selftest():
    """Tiny fake sources; checks name-based cppe mapping, splitting, resizing and yaml."""
    tmp = Path(tempfile.mkdtemp())
    try:
        june_names = "helmet gloves vest boots goggles none Person no_helmet no_goggle no_gloves no_boots".split()
        nov_names = "helmet gloves vest boots goggles Person no_helmet no_goggle no_gloves no_boots forklift no_vest".split()

        june = tmp / "cppe_june"  # has a test split, Person = 6
        for split in ("train", "val", "test"):
            (june / "images" / split).mkdir(parents=True)
            (june / "labels" / split).mkdir(parents=True)
            Image.new("RGB", (64, 48)).save(june / "images" / split / "a.jpg")
            # Person, helmet, boots(drop), gloves, no_helmet(drop)
            (june / "labels" / split / "a.txt").write_text(
                "6 .5 .5 .4 .8\n0 .5 .2 .1 .1\n3 .5 .9 .1 .1\n1 .3 .6 .05 .05\n7 .1 .1 .1 .1\n")
        (june / "data.yaml").write_text(yaml.safe_dump({"names": dict(enumerate(june_names))}))

        nov = tmp / "cppe_nov"  # no test split, Person = 5, no_helmet = 6
        for split in ("train", "val"):
            (nov / "images" / split).mkdir(parents=True)
            (nov / "labels" / split).mkdir(parents=True)
        for i in range(20):
            Image.new("RGB", (64, 48)).save(nov / "images" / "val" / f"v{i}.jpg")
            (nov / "labels" / "val" / f"v{i}.txt").write_text("5 .5 .5 .4 .8\n6 .5 .2 .1 .1\n")
        (nov / "data.yaml").write_text(yaml.safe_dump({"names": nov_names}))  # list form
        nov_test = sum(_bucket(f"v{i}.jpg", 50, 50) == "test" for i in range(20))

        sh17 = tmp / "sh17"
        (sh17 / "images").mkdir(parents=True)
        (sh17 / "labels").mkdir(parents=True)
        Image.new("RGB", (4000, 2000)).save(sh17 / "images" / "big.jpg")
        # person, glasses, ear(drop), safety-vest, polygon gloves
        (sh17 / "labels" / "big.txt").write_text(
            "0 .5 .5 .5 .9\n8 .5 .2 .05 .02\n1 .4 .2 .01 .02\n16 .5 .5 .3 .3\n9 .1 .1 .2 .1 .2 .3 .1 .3\n")
        (sh17 / "train_files.txt").write_text("/x/y/big.jpg\n")
        (sh17 / "val_files.txt").write_text("")

        data_yaml, images, counts = build(tmp / "out", cppe=[june, nov], sh17=sh17, max_side=1280, workers=2)
        assert 0 < nov_test < 20
        assert images == {"train": 2, "val": 1 + 20 - nov_test, "test": 1 + nov_test}, images
        # Nov: only the person survives (no_helmet must NOT become person)
        assert counts["test"] == Counter({0: 1 + nov_test, 1: 1, 4: 1}), counts["test"]
        assert counts["train"] == Counter({0: 2, 1: 1, 2: 1, 3: 1, 4: 2}), counts["train"]
        with Image.open(tmp / "out" / "train" / "images" / "sh17_big.jpg") as im:
            assert max(im.size) == 1280, im.size
        poly = (tmp / "out" / "train" / "labels" / "sh17_big.txt").read_text().splitlines()[-1]
        assert poly == "4 0.150000 0.200000 0.100000 0.200000", poly
        assert "names: ['person', 'helmet', 'vest', 'goggles', 'gloves']" in data_yaml.read_text()
        print("\nselftest OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="output folder")
    ap.add_argument("--cppe", nargs="+", help="one or more Construction-PPE roots")
    ap.add_argument("--sh17")
    ap.add_argument("--css")
    ap.add_argument("--own")
    ap.add_argument("--max-side", type=int, default=1280)
    ap.add_argument("--workers", type=int)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
    else:
        if not a.out:
            ap.error("--out is required")
        build(a.out, a.cppe, a.sh17, a.css, a.own, a.max_side, a.workers)
