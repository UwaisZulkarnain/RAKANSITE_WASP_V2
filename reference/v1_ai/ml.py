import logging
import warnings

import joblib
import numpy as np

log = logging.getLogger("wasp.ml")


class AnomalyModel:
    def __init__(self, cfg) -> None:
        self.available = False
        self.threshold = -0.68
        try:
            model_dir = cfg.base_dir / "esp32" / "model"
            self.model_analog = joblib.load(model_dir / "model_analog.pkl")
            self.model_env = joblib.load(model_dir / "model_env.pkl")
            self.scaler_analog = joblib.load(model_dir / "scaler_analog.pkl")
            self.scaler_env = joblib.load(model_dir / "scaler_env.pkl")
            self.available = True
            log.info("ML models loaded")
        except Exception as exc:
            log.warning("ML model load failed: %s", type(exc).__name__)

    def predict(self, sensor: dict) -> dict:
        base = {"anomaly": False, "label": "Normal", "combined_score": 0.0,
                "env_score": 0.0, "analog_score": 0.0, "threshold": None}
        if not self.available:
            return base
        if sensor.get("temperature") is None or sensor.get("humidity") is None:
            return {**base, "threshold": self.threshold}
        try:
            warnings.filterwarnings("ignore", category=UserWarning, module="sklearn")
            temp = sensor.get("temperature", 0.0)
            humidity = sensor.get("humidity", 0.0)
            mic_level = sensor.get("sound", 0.0)
            mq2_raw = sensor.get("gas_raw", 0.0)
            env = self.scaler_env.transform([[temp - 2.0, humidity + 29.0]])
            analog = self.scaler_analog.transform([[float(mic_level), float(mq2_raw)]])
            env_score = self.model_env.score_samples(env)[0]
            analog_score = self.model_analog.score_samples(analog)[0]
            combined = 0.4 * env_score + 0.6 * analog_score
            anomaly = combined < self.threshold
            return {
                "anomaly": bool(anomaly),
                "combined_score": float(round(combined, 4)),
                "env_score": float(round(env_score, 4)),
                "analog_score": float(round(analog_score, 4)),
                "threshold": float(round(self.threshold, 4)),
                "label": "ANOMALY" if anomaly else "Normal",
            }
        except Exception:
            log.exception("ML prediction failed")
            return {**base, "threshold": self.threshold}
