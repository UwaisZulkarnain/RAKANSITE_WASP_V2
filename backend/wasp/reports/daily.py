import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta

log = logging.getLogger("wasp.report")


def _generate_narrative_report(report_data, cfg, llm=None):
    if llm and getattr(llm, "groq_client", None):
        try:
            response = llm.groq_client.chat.completions.create(
                model=llm.model,
                messages=[
                    {"role": "system", "content": "Write a professional concise OSHA-style safety report in English."},
                    {"role": "user", "content": "Today's site data:\n" + json.dumps(report_data, indent=2)},
                ],
                temperature=0.3,
                max_tokens=500,
            )
            return response.choices[0].message.content.strip()
        except Exception as exc:
            log.warning("Groq narrative failed: %s", type(exc).__name__)
    date_str = report_data.get("date", "unknown")
    lines = [f"WASP Daily Safety Report - {date_str}", "=" * 50, "",
             f"Total Alerts Today: {report_data.get('total_alerts', 0)}",
             f"Agent Decisions: {report_data.get('total_agent_decisions', 0)}", "",
             "Alerts by Type:"]
    for alert_type, count in report_data.get("alerts_by_type", {}).items():
        lines.append(f"  - {alert_type}: {count}")
    lines.extend(["", "Risk Level Breakdown:"])
    for risk, count in report_data.get("decisions_by_risk_level", {}).items():
        lines.append(f"  - {risk}: {count}")
    lines.extend(["", f"Peak Temperature: {report_data.get('peak_temperature', 0):.1f}C", "",
                  "--- End of Report ---"])
    return "\n".join(lines)


def daily_report_loop(cfg, store, db, llm=None):
    os.makedirs(cfg.reports_dir, exist_ok=True)
    last_date = None
    while True:
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        if now.hour >= cfg.report_hour and last_date != today:
            today_start = f"{today} 00:00:00"
            tomorrow = (datetime.strptime(today, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d") + " 00:00:00"
            try:
                total_alerts = db.query("SELECT COUNT(*) AS n FROM alerts WHERE timestamp >= ? AND timestamp < ?", (today_start, tomorrow))[0]["n"]
                alert_types = db.query("SELECT alert_type, COUNT(*) AS n FROM alerts WHERE timestamp >= ? AND timestamp < ? GROUP BY alert_type", (today_start, tomorrow))
                total_decisions = db.query("SELECT COUNT(*) AS n FROM agent_decisions WHERE timestamp >= ? AND timestamp < ?", (today_start, tomorrow))[0]["n"]
                risk_rows = db.query("SELECT risk_level, COUNT(*) AS n FROM agent_decisions WHERE timestamp >= ? AND timestamp < ? GROUP BY risk_level", (today_start, tomorrow))
                action_rows = db.query("SELECT decision_json FROM agent_decisions WHERE timestamp >= ? AND timestamp < ?", (today_start, tomorrow))
                actions = {}
                for row in action_rows:
                    try:
                        tier = json.loads(row["decision_json"]).get("action_tier", 1)
                        key = f"tier_{tier}"
                        actions[key] = actions.get(key, 0) + 1
                    except Exception:
                        pass
                alert_rows = db.query("SELECT timestamp AS time, alert_type AS type, details FROM alerts WHERE timestamp >= ? AND timestamp < ? ORDER BY timestamp", (today_start, tomorrow))
                decision_rows_raw = db.query("SELECT timestamp, risk_level, decision_json FROM agent_decisions WHERE timestamp >= ? AND timestamp < ? ORDER BY timestamp", (today_start, tomorrow))
                decision_rows = []
                for row in decision_rows_raw:
                    dj = json.loads(row["decision_json"]) if row["decision_json"] else {}
                    decision_rows.append({"time": row["timestamp"], "risk": row["risk_level"], "reason": dj.get("reasoning", ""), "tier": dj.get("action_tier", 1)})
                report = {
                    "date": today,
                    "total_alerts": total_alerts,
                    "total_agent_decisions": total_decisions,
                    "alerts_by_type": {r["alert_type"]: r["n"] for r in alert_types},
                    "decisions_by_risk_level": {r["risk_level"]: r["n"] for r in risk_rows},
                    "actions_by_tier": actions,
                    "peak_temperature": max(store.sensor().get("temperature") or 0, 0),
                    "alerts": alert_rows,
                    "agent_decisions": decision_rows,
                }
                json_path = cfg.reports_dir / f"daily_report_{today}.json"
                json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
                txt_path = cfg.reports_dir / f"daily_report_{today}.txt"
                txt_path.write_text(_generate_narrative_report(report, cfg, llm), encoding="utf-8")
                last_date = today
                log.info("daily reports saved")
            except Exception:
                log.exception("daily report failed")
        time.sleep(60)
