import sys
from datetime import datetime
from pathlib import Path


def generate(cfg, store, db) -> tuple[str, str | None]:
    cfg.reports_dir.mkdir(parents=True, exist_ok=True)
    if str(cfg.base_dir) not in sys.path:
        sys.path.insert(0, str(cfg.base_dir))
    from wasp.reports.pdf_report import generate_report, save_violation_screenshot
    from wasp.web.api import legacy_sensor, legacy_cv
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = cfg.reports_dir / f"safety_report_{ts}.pdf"
    cv = store.cv()
    frame = store.frame()
    screenshot = save_violation_screenshot(frame, legacy_cv(cv), str(cfg.reports_dir))
    decision = store.decision() or {}
    generate_report(
        output_path=str(output_path),
        sensor_data=legacy_sensor(store.sensor()),
        cv_state=legacy_cv(cv),
        db_path=str(cfg.db_path),
        reports_dir=str(cfg.reports_dir),
        ml_result=decision.get("ml"),
    )
    return output_path.name, Path(screenshot).name if screenshot else None
