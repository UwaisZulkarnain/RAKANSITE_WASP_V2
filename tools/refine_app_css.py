import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "backend" / "wasp" / "web" / "static" / "css" / "app.css"


def main():
    text = PATH.read_text(encoding="utf-8")
    text = text.replace(".app:not([data-hazard]) {}\n", "")
    names = (
        r"\.main\s*\{[^}]*\}",
        r"\.camera-panel\s*\{[^}]*\}",
        r"\.side\s*\{[^}]*\}",
        r"\.side\s*>\s*\.panel\s*\{[^}]*\}",
        r"\.people-panel\s*\{[^}]*\}",
        r"\.people-list\s*\{[^}]*\}",
        r"\.events-panel\s*\{[^}]*\}",
        r"\.banner\s*\{[^}]*\}",
        r"@media\s*\(max-width:\s*1199px\)\s*\{.*?\}\s*(?=@media|$)",
    )
    for pattern in names:
        text = re.sub(pattern, "", text, flags=re.DOTALL)
    text = re.sub(r"font-size:\s*(?:[0-9]*\.?[0-9]+)px", lambda m: "font-size: 12px" if float(re.search(r"[0-9.]+", m.group(0)).group()) < 12 else m.group(0), text)
    text = re.sub(r"font:\s*([0-9]{3,4}\s+)?([0-9]*\.?[0-9]+)px\b", lambda m: "font:" + (m.group(1) or "") + " 12px", text)
    text = text.replace(".mode-button { height: 25px;", ".mode-button { height: 30px;")
    text = text.replace(".banner {", ".banner { ")
    text += "\n.banner { grid-row: auto; grid-column: auto; align-self: auto; margin: 0; }\n"
    text += ".link-chip,.cloud-summary,.mode-summary,.mode-controls,.mode-button,.copy-reason,.decision-meta,#decision-reasons,.small-line,.status-badge,.chip { font-size: 12px; }\n"
    PATH.write_text(text, encoding="utf-8")
    print("app.css refined")


if __name__ == "__main__":
    main()
