import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from wasp.actions.tts import TTS
from wasp.config import BASE_DIR
from wasp.decision.rules import TTS_TEXT, ppe_tts


def main():
    tts = TTS.__new__(TTS)
    tts.warnings_dir = BASE_DIR / "assets" / "tts"
    checks = dict(TTS_TEXT)
    for missing in (["helmet"], ["vest"], ["helmet", "vest"]):
        key, text = ppe_tts(missing)
        checks[key] = text

    missing_keys = []
    for key, text in checks.items():
        path = tts.path_for(text)
        found = path.is_file()
        print("{} {} {}".format(key, path.name, "FOUND" if found else "MISSING"))
        if not found:
            missing_keys.append(key)
    print("MISSING_KEYS {}".format(",".join(missing_keys) if missing_keys else "none"))


if __name__ == "__main__":
    main()
