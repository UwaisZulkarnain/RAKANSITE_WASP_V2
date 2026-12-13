import json
import sqlite3
import threading
from datetime import datetime
import logging

log = logging.getLogger("wasp.db")


class Database:
    def __init__(self, path) -> None:
        self.path = str(path)
        self.lock = threading.Lock()
        self._init()

    def _init(self) -> None:
        with self.lock:
            conn = sqlite3.connect(self.path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT,
                    alert_type TEXT,
                    details TEXT,
                    status TEXT DEFAULT 'ACTIVE'
                );
                CREATE TABLE IF NOT EXISTS agent_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT,
                    context_json TEXT,
                    decision_json TEXT,
                    risk_level TEXT,
                    model_used TEXT,
                    tool_calls TEXT,
                    response_time_ms INTEGER DEFAULT 0
                );
            """)
            conn.commit()
            conn.close()

    def log_alert(self, alert_type: str, details: str) -> None:
        with self.lock:
            conn = sqlite3.connect(self.path, check_same_thread=False)
            conn.execute("INSERT INTO alerts (timestamp, alert_type, details) VALUES (?, ?, ?)",
                         (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), alert_type, details))
            conn.commit()
            conn.close()
        log.info("%s: %s", alert_type, details)

    def log_decision(self, a, model_used="rules", tool_calls=None, response_time_ms=0) -> None:
        decision_json = {
            "risk_level": a.risk,
            "reasoning": a.environment.message + " " + a.vision.message,
            "speak_bm": a.tts_text or "",
            "speak_en": "",
            "action_tier": a.tier,
            "notify_supervisor": a.tier >= 3,
            "log_note": f"{a.risk}: " + ("; ".join(a.reasons) or "site safe"),
        }
        context_json = {
            "environment": a.environment,
            "vision": a.vision,
            "heat_index_c": a.heat_index_c,
            "stale": a.sensor_stale,
        }
        with self.lock:
            conn = sqlite3.connect(self.path, check_same_thread=False)
            conn.execute("""INSERT INTO agent_decisions
                (timestamp, context_json, decision_json, risk_level, model_used, tool_calls, response_time_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 json.dumps(context_json, default=vars),
                 json.dumps(decision_json),
                 a.risk, model_used,
                 json.dumps(tool_calls) if tool_calls else None,
                 response_time_ms))
            conn.commit()
            conn.close()

    def recent_alerts(self, limit=20, today_only=True) -> list[dict]:
        with self.lock:
            conn = sqlite3.connect(self.path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            if today_only:
                rows = conn.execute(
                    "SELECT * FROM alerts WHERE timestamp >= ? ORDER BY id DESC LIMIT ?",
                    (datetime.now().strftime("%Y-%m-%d 00:00:00"), limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            conn.close()
        return [dict(r) for r in rows]

    def recent_decisions(self, limit=10) -> list[dict]:
        with self.lock:
            conn = sqlite3.connect(self.path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM agent_decisions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            conn.close()
        decisions = []
        for r in rows:
            dj = json.loads(r["decision_json"]) if r["decision_json"] else {}
            decisions.append({
                "id": r["id"], "timestamp": r["timestamp"], "context_json": r["context_json"],
                "decision_json": dj, "risk_level": r["risk_level"], "model_used": r["model_used"],
                "tool_calls": json.loads(r["tool_calls"]) if r["tool_calls"] else [],
                "response_time_ms": r["response_time_ms"],
                "reasoning": dj.get("reasoning", ""), "action_tier": dj.get("action_tier"),
                "speak_bm": dj.get("speak_bm", ""), "speak_en": dj.get("speak_en", ""),
            })
        return decisions

    def query(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            conn = sqlite3.connect(self.path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, args).fetchall()
            conn.close()
        return [dict(r) for r in rows]
