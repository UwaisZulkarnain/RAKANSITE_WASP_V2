from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "backend" / "wasp" / "web"


def main():
    source_css = WEB / "static" / "css"
    classic_css = WEB / "static" / "classic"
    classic_css.mkdir(parents=True, exist_ok=True)
    classic_js = WEB / "static" / "classic"
    classic_js.mkdir(parents=True, exist_ok=True)
    for name in ("tokens.css", "app.css"):
        (classic_css / name).write_bytes((source_css / name).read_bytes())
    source_js = WEB / "static" / "js" / "app.js"
    (classic_js / "app.js").write_bytes(source_js.read_bytes())

    source = (WEB / "templates" / "index.html").read_text(encoding="utf-8")
    source = source.replace("/static/css/tokens.css", "/static/classic/tokens.css")
    source = source.replace("/static/css/app.css", "/static/classic/app.css")
    source = source.replace("/static/js/app.js", "/static/classic/app.js")
    source = source.replace("<title>WASP · Site HMI</title>", "<title>WASP · Site HMI (classic)</title>")
    (WEB / "templates" / "classic.html").write_text(source, encoding="utf-8")
    print("classic freeze complete")


if __name__ == "__main__":
    main()
