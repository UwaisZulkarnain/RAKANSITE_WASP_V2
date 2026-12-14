import os
os.environ.setdefault("YOLO_VERBOSE", "False")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

import logging
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import wasp
from wasp.config import load_config
from wasp.logging_setup import setup_logging
from wasp.state import Store
from wasp.storage.db import Database
from wasp.comm.normalize import normalize
from wasp.comm.source_manager import SensorSourceManager
from wasp.comm.mode_controller import ModeController
from wasp.comm.serial_reader import SerialReader
from wasp.comm.network import NetworkState, start_status_poller
from wasp.comm.beacon import Beacon
from wasp.actions.tts import TTS
from wasp.actions.notify import Notifier
from wasp.decision.engine import DecisionEngine
from wasp.vision.detector import Detector
from wasp.reports.daily import daily_report_loop
from wasp.web.app import AppContext, create_app
from wasp.web.insights import Insights
from wasp.decision.advisory import Advisory
from wasp.ml_log import MlLogger


def main() -> None:
    cfg = load_config()
    setup_logging(cfg)
    os.chdir(cfg.base_dir)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    cfg.reports_dir.mkdir(parents=True, exist_ok=True)
    cfg.tts_dir.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("wasp")
    log.info(
        "WASP v%s start port=%s serial=%s cloud=%s ml=false llm=false tts=%s groq_key_set=%s thresholds=%s",
        wasp.__version__, cfg.port, cfg.serial_port, cfg.cloud_enabled,
        cfg.tts_enabled, bool(cfg.groq_api_key),
        {"hi_moderate_c": cfg.th.hi_moderate_c, "hi_high_c": cfg.th.hi_high_c,
         "hi_very_high_c": cfg.th.hi_very_high_c, "gas_medium": cfg.th.gas_medium,
         "gas_high": cfg.th.gas_high, "humid_advice": cfg.th.humid_advice,
         "sensor_stale_s": cfg.th.sensor_stale_s},
    )
    store = Store()
    db = Database(cfg.db_path)
    manager = SensorSourceManager(
        lambda data: store.update_sensor(normalize(data)), cfg.base_dir, device_id=cfg.device_id
    )
    network = NetworkState()
    serial = SerialReader(cfg, manager, network)
    mode_controller = ModeController(
        cfg.device_id, manager, serial, cloud_sync_enabled=True, start_worker=True
    )
    serial.start()
    start_status_poller(serial)
    beacon = None
    if cfg.beacon_enabled:
        beacon = Beacon(cfg.port, cfg.device_id, cfg.beacon_port)
        beacon.start()
        log.info("[comm] laptop beacon on udp %s", cfg.beacon_port)
    if cfg.cloud_enabled:
        threading.Thread(target=manager.poll_cloud, daemon=True, name="cloud").start()
    else:
        log.info("[comm] cloud reader disabled (WASP_CLOUD=0)")
    tts = TTS(cfg.tts_dir, cfg.tts_enabled)
    notifier = Notifier()
    Detector(cfg, store).start()
    DecisionEngine(cfg, store, db, tts, notifier, serial, ml=None, llm=None).start()
    threading.Thread(target=daily_report_loop, args=(cfg, store, db, None),
                     daemon=True, name="daily-report").start()
    insights = Insights(store, db, cfg.data_dir).start()
    advisory = Advisory(store, db, cfg.th, serial).start()
    MlLogger(store, cfg.data_dir).start()
    ctx = AppContext(cfg, store, db, manager, serial, mode_controller, network=network, beacon=beacon,
                     insights=insights, advisory=advisory)
    app = create_app(ctx)
    app.run(host=cfg.host, port=cfg.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
