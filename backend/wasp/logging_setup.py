import logging
from logging.handlers import RotatingFileHandler


def setup_logging(cfg) -> None:
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    file_handler = RotatingFileHandler(cfg.logs_dir / "wasp.log", maxBytes=2 * 1024 * 1024, backupCount=3)
    file_handler.setFormatter(formatter)
    root.addHandler(console)
    root.addHandler(file_handler)
