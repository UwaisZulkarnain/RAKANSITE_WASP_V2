import cv2
import logging
import time
from dataclasses import dataclass
from datetime import datetime

from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from flask_cors import CORS

from wasp.web.api import build_state, legacy_cv, legacy_sensor, network_snapshot
from wasp.comm.network import build_command
from wasp.reports.ondemand import generate as generate_report
from wasp.web.live import LiveFeed


@dataclass
class AppContext:
    cfg: object
    store: object
    db: object
    manager: object
    serial: object
    mode_controller: object
    network: object = None
    beacon: object = None
    insights: object = None
    advisory: object = None


def create_app(ctx: AppContext) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    CORS(app)
    cfg, store, db = ctx.cfg, ctx.store, ctx.db
    live = LiveFeed(
        store,
        getattr(cfg, "live_jpeg_quality", 80),
        getattr(cfg, "live_max_fps", 30),
    )

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/classic")
    def classic():
        return render_template("classic.html")

    @app.route("/api/cv/live")
    def cv_live():
        return Response(live.stream(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.route("/video_feed")
    def video_feed():
        def generate():
            last_id = None
            while True:
                frame, frame_id = store.frame_with_id()
                if frame_id == last_id:
                    time.sleep(0.01)
                    continue
                last_id = frame_id
                if frame is not None:
                    ret, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ret:
                        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buffer.tobytes() + b"\r\n"
                time.sleep(0.05)
        return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")

    @app.route("/api/state")
    def api_state():
        return jsonify(build_state(ctx))

    @app.route("/api/insights")
    def api_insights():
        insights = getattr(ctx, "insights", None)
        if insights is None:
            return jsonify({"error": "insights unavailable"}), 503
        return jsonify(insights.snapshot())

    @app.route("/api/snapshots/<int:alert_id>.jpg")
    def api_snapshot(alert_id):
        insights = getattr(ctx, "insights", None)
        if insights is None or not insights.has_snapshot(alert_id):
            return jsonify({"error": "not found"}), 404
        response = send_from_directory(str(insights.snap_dir), f"{alert_id}.jpg", mimetype="image/jpeg")
        response.headers["Cache-Control"] = "public, max-age=86400, immutable"
        return response

    @app.route("/api/wifi", methods=["GET", "POST"])
    def api_wifi():
        if getattr(ctx, "network", None) is None:
            return jsonify({"error": "network state unavailable"}), 503
        if request.method == "GET":
            return jsonify(network_snapshot(ctx))
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return jsonify({"error": "local only"}), 403
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object required"}), 400
        action = str(payload.get("action", ""))
        line, error = build_command(action, payload)
        if error:
            return jsonify({"error": error}), 400
        sent = ctx.serial.send_raw(line)
        if sent and action in ("add", "delete", "roam"):
            ctx.serial.send_raw("WIFI")
        return jsonify({"sent": sent, "action": action, "error": None if sent else "XIAO not connected over USB"})

    @app.route("/api/sensors")
    def api_sensors():
        return jsonify(legacy_sensor(store.sensor()))

    @app.route("/api/cv")
    def api_cv():
        return jsonify(legacy_cv(store.cv()))

    @app.route("/api/alerts")
    def api_alerts():
        return jsonify(db.recent_alerts(20, today_only=False))

    @app.route("/api/assessment")
    def api_assessment():
        a = store.decision()
        ml = (a or {}).get("ml") if a else None
        if not a:
            return jsonify({
                "timestamp": datetime.now().isoformat(), "mode": "RULES", "ml": None,
                "environment": {"risk": "LOW", "message": "Assessment unavailable.", "facts": []},
                "vision": {"risk": "LOW", "message": "Assessment unavailable.", "facts": []},
                "combined": {"risk": "LOW", "message": "Assessment unavailable.", "action_tier": 1, "facts": []},
            })
        return jsonify({
            "timestamp": a.get("ts"),
            "mode": "RULES",
            "ml": ml,
            "environment": a["environment"],
            "vision": a["vision"],
            "combined": {"risk": a["risk"], "message": a["message"], "action_tier": a["tier"], "facts": a["reasons"]},
        })

    @app.route("/api/agent")
    def api_agent():
        return jsonify(db.recent_decisions(10))

    @app.route("/api/ml")
    def api_ml():
        return jsonify({"enabled": False})

    @app.route("/api/agent/mode", methods=["GET", "POST"])
    def agent_mode():
        if request.method == "GET":
            return jsonify({"mode": "rules"})
        if request.method == "POST":
            return jsonify({"mode": "rules", "status": "unchanged"})

    @app.route("/ingest", methods=["POST"])
    def ingest():
        if cfg.ingest_token and request.headers.get("X-WASP-Token") != cfg.ingest_token:
            return jsonify({"error": "forbidden"}), 403
        payload = request.get_json(silent=True)
        rows = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
        accepted = sum(1 for row in rows if ctx.manager.submit("lan", row))
        advisory = getattr(ctx, "advisory", None)
        sim = 1 if advisory is not None and advisory.sim_requested else 0
        return jsonify({"accepted": accepted, **ctx.mode_controller.lan_response(), "sim": sim})

    @app.route("/api/comm")
    def api_comm():
        return jsonify(ctx.manager.status())

    @app.route("/api/mode", methods=["GET", "POST"])
    def api_mode():
        if request.method == "GET":
            sensor = store.sensor()
            return jsonify(ctx.mode_controller.status(sensor, ctx.manager.status()))
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return jsonify({"error": "local only"}), 403
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object required"}), 400
        try:
            result = ctx.mode_controller.set_mode(
                payload.get("mode"), payload.get("copy"), payload.get("channels")
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(result)

    @app.route("/api/sim", methods=["GET", "POST"])
    def api_sim():
        advisory = getattr(ctx, "advisory", None)
        if advisory is None:
            return jsonify({"error": "advisory unavailable"}), 503
        if request.method == "POST":
            if request.remote_addr not in ("127.0.0.1", "::1"):
                return jsonify({"error": "local only"}), 403
            payload = request.get_json(silent=True) or {}
            advisory.set_sim(bool(payload.get("on")))
        return jsonify({"requested": advisory.sim_requested, "actual": bool(store.sensor().get("sim"))})

    @app.route("/api/node/command", methods=["POST"])
    def node_command():
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return jsonify({"error": "local only"}), 403
        payload = request.get_json(silent=True) or {}
        cmd = str(payload.get("cmd", "")).upper()
        if cmd not in ("ALERT", "STATUS", "NOCLOUD", "CLOUD", "NOLAN", "LAN", "LEDTEST"):
            return jsonify({"error": "invalid command"}), 400
        return jsonify({"sent": ctx.serial.send(cmd)})

    @app.route("/api/report/generate", methods=["POST"])
    def report_generate():
        try:
            report_name, screenshot_name = generate_report(cfg, store, db)
            db.log_alert("REPORT_GENERATED", f"On-demand report: {report_name}")
            return jsonify({"status": "ok", "report": report_name, "screenshot": screenshot_name,
                            "timestamp": datetime.now().strftime("%Y%m%d_%H%M%S")})
        except Exception as exc:
            logging.getLogger("wasp.report").exception("on-demand report failed")
            return jsonify({"status": "error", "message": str(exc)}), 500

    @app.route("/reports/<path:filename>")
    def serve_report(filename):
        return send_from_directory(str(cfg.reports_dir), filename)

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    return app
