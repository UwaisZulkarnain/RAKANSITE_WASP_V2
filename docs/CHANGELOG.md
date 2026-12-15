# WASP changelog

## Unreleased

- Made the edge AI visible: the Decision panel is split into RULES (decide) and EDGE AI (predicts) with an anomaly meter, now vs 5 min forecasts, model status and the AI's lead time over the rules; EDGE AI status chip in the header, forecast marker on the Showcase heat gauge, compact EDGE AI chips in narrow layouts and the Showcase ribbon. Fixed the PlatformIO commands in the README and cheatsheet (`run -d`).

- Added the edge ML layer on the XIAO: anomaly detection plus 5 min heat index and gas forecasts, trained on simulated Kuala Lumpur site data and exported to C (`ml/`). The backend turns them into advisory early warnings (ML ANOMALY, HEAT/GAS HIGH IN N MIN, ML_ events, forecast lines on the trend charts); the rules still make every decision. Added SITE REPLAY (a simulated site day played through the XIAO's real models, `R`), a per-sample ML data logger and `tools/ml_check.py`.

- Polished the new layouts: SITE TODAY counts alarms, not the 30 s RISK_HIGH reminders; back-to-back repeat events merge into one entry with a count; the risk strip is rebuilt from the decision log after a restart; tile state words no longer wipe label markup, so Rails and Showcase show a short HEAT INDEX label. Cut browser CPU with an alarm on: Rails with FX from 115% to 52%, Monitor with FX from 51% to 37% (rails no longer blur live video; FX-only redraws capped at 15/s).

- Added Rails and Showcase layouts (`L`), environment state colours AUTO/GREY/SOFT/FULL (`C`) and a read-only insights service: last-hour risk timeline, safe-time board, PPE compliance, shift summary, alarm snapshots and a heat index gauge. Fixed saved grid layouts not restoring after reload.

- Fixed camera FIT to show the whole frame with ambient sides by default, capped worker zoom while keeping the head in view, pinned the guidance strip, and resized Camera Focus panels to fit.

- Added Steel, Carbon and Field skins, WASP logo and icons, camera FILL/FIT with overlay effects, updated layout presets, branded PDF reports, setup page logo assets and look-check tools.

- Added multi-hotspot WiFi, laptop auto-find, phone setup page, conservative auto-switching and dashboard network controls; cloud uploads now occur only when Cloud copy is ticked or CLOUD mode is selected.

- Added a resizable high-performance dashboard with browser-drawn PPE overlays, range bars, people crops, event filters and a frozen classic view.

- Refined CV checks with pose-based body points, tracking, state smoothing, framing fixes and on-screen guidance. Added MJPG capture handling and private clip evaluation tools.

## v2.0.0b2 (Dec 2026)

- Switched to Bon's YOLO26s PPE model at 640 px with a gloves hand zone; boots are no longer detected.
- Added the webcam status bar showing model, CUDA/CPU, FPS, GPU, persons, violations, confidence and image size.
- Moved to a single laptop with a modular Python backend.
- Added XIAO ESP32-S3 LAN, serial and Supabase cloud tiers with first-copy-wins delivery.
- Added XIAO status LED and dashboard mode control for AUTO, LAN, CLOUD and SERIAL.
- Split the backend into communication, state, decision, vision, reports and web modules.
- Added one rulebook with heat index, deadband and clear delay.
- Added a 2 Hz decision loop independent of camera frames.
- Added the Site HMI dashboard with ISA-101 grey styling, construction signage and Saira fonts.
- Kept secrets in `.env` and `firmware/xiao_sensor_node/src/secrets.h`.
- Added tests and command/checker tools.
- Kept old ML and LLM code only as read-only reference.

## v1 (May 2026 showcase)

- Used two laptops connected by MQTT.
- Used an ESP32 DevKit.
- Kept the backend in a roughly 4,800-line single file.
- Used LLM decisions with Groq/Ollama for HIGH/CRITICAL cases.
- Ran decisions inside the camera loop.
- Duplicated risk logic across multiple places.
- Kept dashboard HTML inside Python.
- Included hardcoded secrets.
