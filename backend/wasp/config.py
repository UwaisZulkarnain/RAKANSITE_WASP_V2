import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


def _env(name, default, cast=str):
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    if cast is bool:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if cast is tuple:
        return tuple(int(x) for x in raw.split(",") if x.strip())
    return cast(raw)


@dataclass(frozen=True)
class Thresholds:
    hi_moderate_c: float
    hi_high_c: float
    hi_very_high_c: float
    gas_medium: int
    gas_high: int
    humid_advice: float
    sensor_stale_s: float
    hi_deadband_c: float = 1.0
    gas_deadband: int = 100


@dataclass(frozen=True)
class Config:
    base_dir: Path
    db_path: Path
    data_dir: Path
    logs_dir: Path
    reports_dir: Path
    tts_dir: Path
    host: str
    port: int
    serial_port: str
    device_id: str
    serial_baud: int
    ingest_token: str
    cloud_enabled: bool
    model_path: Path
    cv_conf: float
    cv_imgsz: int
    cv_use_pose: bool
    cv_pose_model: Path
    cv_half: bool
    cv_track: bool
    cam_width: int
    cam_height: int
    cam_fps: int
    cv_class_conf: dict
    cv_kp_conf: float
    cv_min_person_px: int
    cv_smooth_frames: int
    cv_worn_ratio: float
    live_jpeg_quality: int
    live_max_fps: int
    model_label: str
    camera_indices: tuple
    use_xiao_cam: bool
    xiao_stream_url: str
    simulate_cv: bool
    decision_hz: float
    heat_window_s: float
    event_hold_s: float
    clear_delay_s: float
    tts_cooldown_s: float
    medium_cooldown_s: float
    high_cooldown_s: float
    low_log_every_s: float
    tts_enabled: bool
    groq_api_key: str
    groq_model: str
    report_hour: int
    th: Thresholds
    beacon_enabled: bool = True
    beacon_port: int = 47800


def load_config() -> Config:
    data_dir = BASE_DIR / "data"
    logs_dir = data_dir / "logs"
    reports_dir = data_dir / "reports"
    simulate_cv = _env("WASP_SIMULATE_CV", False, bool)
    th = Thresholds(
        hi_moderate_c=_env("WASP_HI_MODERATE_C", 32.8, float),
        hi_high_c=_env("WASP_HI_HIGH_C", 39.4, float),
        hi_very_high_c=_env("WASP_HI_VERY_HIGH_C", 46.1, float),
        gas_medium=_env("WASP_GAS_MEDIUM", 2250, int),
        gas_high=_env("WASP_GAS_HIGH", 3000, int),
        humid_advice=_env("WASP_HUMID_ADVICE", 80.0, float),
        sensor_stale_s=_env("WASP_SENSOR_STALE_S", 10.0, float),
        hi_deadband_c=_env("WASP_HI_DEADBAND_C", 1.0, float),
        gas_deadband=_env("WASP_GAS_DEADBAND", 100, int),
    )
    model_path = BASE_DIR / _env(
        "WASP_MODEL",
        "computer_vision/wasp_ppe5_yolo26s/ppe5_yolo26s.pt",
    )
    class_conf_raw = _env(
        "WASP_CV_CLASS_CONF",
        "person=0.45,helmet=0.45,vest=0.45,goggles=0.35,gloves=0.30,boots=0.35",
    )
    cv_class_conf = {
        name.strip(): float(value.strip())
        for name, value in (entry.split("=", 1) for entry in class_conf_raw.split(",") if "=" in entry)
    }
    cv_conf = min(cv_class_conf.values())
    return Config(
        base_dir=BASE_DIR,
        db_path=data_dir / ("wasp_sim.db" if simulate_cv else "wasp.db"),
        data_dir=data_dir,
        logs_dir=logs_dir,
        reports_dir=reports_dir,
        tts_dir=BASE_DIR / "assets" / "tts",
        host=_env("WASP_HOST", "0.0.0.0"),
        port=_env("WASP_PORT", 5000, int),
        serial_port=_env("WASP_SERIAL_PORT", "COM10"),
        device_id=_env("WASP_DEVICE_ID", "xiao-01"),
        serial_baud=_env("WASP_SERIAL_BAUD", 115200, int),
        ingest_token=_env("WASP_INGEST_TOKEN", ""),
        cloud_enabled=_env("WASP_CLOUD", False, bool),
        beacon_enabled=_env("WASP_BEACON", True, bool),
        beacon_port=_env("WASP_BEACON_PORT", 47800, int),
        model_path=model_path,
        cv_conf=cv_conf,
        cv_imgsz=_env("WASP_CV_IMGSZ", 640, int),
        cv_use_pose=_env("WASP_CV_POSE", True, bool),
        cv_pose_model=BASE_DIR / _env("WASP_POSE_MODEL", "models/yolo26n-pose.pt"),
        cv_half=_env("WASP_CV_HALF", True, bool),
        cv_track=_env("WASP_CV_TRACK", True, bool),
        cam_width=_env("WASP_CAM_WIDTH", 640, int),
        cam_height=_env("WASP_CAM_HEIGHT", 480, int),
        cam_fps=_env("WASP_CAM_FPS", 30, int),
        cv_class_conf=cv_class_conf,
        cv_kp_conf=_env("WASP_CV_KP_CONF", 0.5, float),
        cv_min_person_px=_env("WASP_CV_MIN_PERSON_PX", 120, int),
        cv_smooth_frames=_env("WASP_CV_SMOOTH_FRAMES", 10, int),
        cv_worn_ratio=_env("WASP_CV_WORN_RATIO", 0.4, float),
        live_jpeg_quality=_env("WASP_LIVE_JPEG_QUALITY", 80, int),
        live_max_fps=_env("WASP_LIVE_MAX_FPS", 30, int),
        model_label=model_path.stem,
        camera_indices=_env("WASP_CAMERAS", (0, 1, 2), tuple),
        use_xiao_cam=_env("WASP_USE_XIAO_CAM", False, bool),
        xiao_stream_url=_env("WASP_XIAO_STREAM", "http://192.168.4.1:81/stream"),
        simulate_cv=simulate_cv,
        decision_hz=_env("WASP_DECISION_HZ", 2.0, float),
        heat_window_s=_env("WASP_HEAT_WINDOW_S", 60.0, float),
        event_hold_s=_env("WASP_EVENT_HOLD_S", 1.0, float),
        clear_delay_s=_env("WASP_CLEAR_DELAY_S", 10.0, float),
        tts_cooldown_s=_env("WASP_TTS_COOLDOWN_S", 15.0, float),
        medium_cooldown_s=_env("WASP_MEDIUM_COOLDOWN_S", 60.0, float),
        high_cooldown_s=_env("WASP_HIGH_COOLDOWN_S", 30.0, float),
        low_log_every_s=_env("WASP_LOW_LOG_S", 60.0, float),
        tts_enabled=_env("WASP_TTS", True, bool),
        groq_api_key=_env("GROQ_API_KEY", ""),
        groq_model=_env("WASP_GROQ_MODEL", "llama-3.1-8b-instant"),
        report_hour=_env("WASP_REPORT_HOUR", 18, int),
        th=th,
    )
