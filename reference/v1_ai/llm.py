import json
import logging
import threading
import time
from datetime import datetime, timedelta

import requests

TOOL_DEFINITIONS = [
    {"type": "function", "function": {"name": "get_sensor_trend", "description": "Get average sensor readings", "parameters": {"type": "object", "properties": {"minutes": {"type": "integer", "default": 5}}}}},
    {"type": "function", "function": {"name": "get_violation_history", "description": "Get violation history", "parameters": {"type": "object", "properties": {"minutes": {"type": "integer", "default": 10}}}}},
    {"type": "function", "function": {"name": "get_worker_count", "description": "Get current workers", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "trigger_esp32_alert", "description": "Send alert to ESP32", "parameters": {"type": "object", "properties": {}}}},
]
log = logging.getLogger("wasp.llm")


class WASPAgent:
    def __init__(self, cfg, store, db, node) -> None:
        self.cfg, self.store, self.db, self.node = cfg, store, db, node
        self.lock = threading.Lock()
        self.groq_client = None
        self.model_active = "none"
        self.last_response_time_ms = 0
        self.last_tool_calls = []
        self.last_report_date = None
        self.model = cfg.groq_model
        if cfg.groq_api_key:
            try:
                from groq import Groq
                self.groq_client = Groq(api_key=cfg.groq_api_key)
                log.info("Groq client ready")
            except Exception as exc:
                log.warning("Groq initialization failed: %s", type(exc).__name__)

    def explain_async(self, assessment) -> None:
        if not self.lock.acquire(blocking=False):
            return
        def work():
            try:
                context = {
                    "sensor": self.store.sensor(),
                    "cv": self.store.cv(),
                    "assessment": assessment.to_dict(),
                }
                result = self.analyze(context)
                if result:
                    self.db.log_decision(assessment, model_used=self.model_active,
                                         tool_calls=self.last_tool_calls,
                                         response_time_ms=self.last_response_time_ms)
            finally:
                self.lock.release()
        threading.Thread(target=work, daemon=True, name="llm").start()

    def analyze(self, context):
        if self.cfg.llm_mode == "ollama":
            try:
                start = time.time()
                resp = requests.post(f"{self.cfg.ollama_url}/api/chat", json={
                    "model": self.cfg.ollama_model,
                    "messages": [
                        {"role": "system", "content": "Return brief safety reasoning as JSON."},
                        {"role": "user", "content": json.dumps(context)},
                    ],
                    "tools": TOOL_DEFINITIONS,
                    "stream": False,
                }, timeout=60)
                resp.raise_for_status()
                message = resp.json().get("message", {})
                self.last_response_time_ms = int((time.time() - start) * 1000)
                self.model_active = "ollama"
                return message.get("content", "")
            except Exception as exc:
                log.warning("Ollama explanation failed: %s", type(exc).__name__)
        if self.groq_client:
            try:
                start = time.time()
                resp = self.groq_client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "system", "content": "Return brief safety reasoning."},
                              {"role": "user", "content": json.dumps(context)}],
                    temperature=0.1, max_tokens=512)
                self.last_response_time_ms = int((time.time() - start) * 1000)
                self.model_active = "groq"
                return resp.choices[0].message.content
            except Exception as exc:
                log.warning("Groq explanation failed: %s", type(exc).__name__)
        return None
