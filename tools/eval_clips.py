import json
import os
os.environ.setdefault("YOLO_VERBOSE", "False")
import sys
from collections import Counter
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from wasp.config import load_config
from wasp.vision.pipeline import PpePipeline


def largest(items):
    if not items:
        return None
    return max(items, key=lambda p: (p["bbox"][2] - p["bbox"][0]) * (p["bbox"][3] - p["bbox"][1]))


def majority(values):
    values = [v for v in values if v is not None]
    return Counter(values).most_common(1)[0][0] if values else None


def main():
    clip_dir = ROOT / "data" / "eval" / "clips"
    expected_path = ROOT / "data" / "eval" / "expected.json"
    if not clip_dir.exists() or not any(clip_dir.glob("*.mp4")):
        print("NO CLIPS RECORDED")
        return 0
    expected = json.loads(expected_path.read_text(encoding="utf-8")) if expected_path.exists() else {}
    print("clip | expected | observed | RESULT")
    total_ppe = total_pose = total_logic = 0.0
    clip_count = 0
    for clip in sorted(clip_dir.glob("*.mp4")):
        name = clip.stem
        if name not in expected:
            continue
        cfg = load_config()
        pipeline = PpePipeline(cfg)
        cap = cv2.VideoCapture(str(clip))
        frames = []
        timings = []
        index = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            result = pipeline.run(frame, index / 30.0)
            largest_person = largest(result.persons)
            frames.append({
                "persons": len(result.persons),
                "framing": largest_person["framing"] if largest_person else None,
                "items": largest_person["items"] if largest_person else {},
                "guidance": result.guidance["code"],
            })
            timings.append(result.timing)
            index += 1
        cap.release()
        if not frames:
            continue
        clip_count += 1
        start = int(len(frames) * 0.40)
        last = frames[start:]
        observed = {
            "persons": round(sum(f["persons"] for f in last) / len(last)),
            "framing": majority([f["framing"] for f in last]),
            "guidance": majority([f["guidance"] for f in last]),
        }
        items = Counter()
        for frame in last:
            items.update(k for k, v in frame["items"].items() if v in ("worn", "missing", "not_visible"))
        combined_items = {}
        for item in ("helmet", "vest", "goggles", "gloves", "boots"):
            states = [f["items"].get(item) for f in last]
            combined_items[item] = Counter(states).most_common(1)[0][0] if states else None
        exp = expected[name]
        passed = True
        if "persons" in exp:
            passed &= observed["persons"] == exp["persons"]
        if "framing" in exp:
            passed &= observed["framing"] == exp["framing"]
        if "guidance" in exp:
            passed &= observed["guidance"] == exp["guidance"]
        for key in ("missing_includes", "not_visible_includes"):
            if key in exp:
                wanted = set(exp[key])
                state = "missing" if key == "missing_includes" else "not_visible"
                actual = {item for item, value in combined_items.items() if value == state}
                passed &= wanted.issubset(actual)
        result_label = "INFO" if exp.keys() == {"notes"} else ("PASS" if passed else "FAIL")
        print("{} | {} | {} | {}".format(name, exp, observed, result_label))
        if timings:
            total_ppe += sum(t["ppe_ms"] for t in timings)
            total_pose += sum(t["pose_ms"] for t in timings)
            total_logic += sum(t["logic_ms"] for t in timings)
    if clip_count and timings:
        total_frames = sum(1 for clip in clip_dir.glob("*.mp4") if clip.stem in expected)
        print("average ms: ppe={:.1f} pose={:.1f} logic={:.1f}".format(
            total_ppe / max(1, sum(max(1, cv2.VideoCapture(str(c)).get(cv2.CAP_PROP_FRAME_COUNT)) for c in clip_dir.glob("*.mp4") if c.stem in expected)),
            total_pose / max(1, sum(max(1, cv2.VideoCapture(str(c)).get(cv2.CAP_PROP_FRAME_COUNT)) for c in clip_dir.glob("*.mp4") if c.stem in expected)),
            total_logic / max(1, sum(max(1, cv2.VideoCapture(str(c)).get(cv2.CAP_PROP_FRAME_COUNT)) for c in clip_dir.glob("*.mp4") if c.stem in expected)),
        ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
