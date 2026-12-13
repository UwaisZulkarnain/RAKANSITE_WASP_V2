import logging
import threading
import time
from collections import deque
from datetime import datetime
from wasp.decision import rules

log = logging.getLogger("wasp.decision")


class DecisionEngine(threading.Thread):
    def __init__(self, cfg, store, db, tts, notifier, node, ml=None, llm=None):
        super().__init__(daemon=True, name="decision")
        self.cfg, self.store, self.db = cfg, store, db
        self.tts, self.notifier, self.node = tts, notifier, node
        self.ml, self.llm = ml, llm
        self._heat_samples: deque[tuple[float, float, float | None]] = deque()
        self._last_heat_seq = None
        self._timers: dict[str, float] = {}
        self._cand_sig: str | None = None
        self._cand_since = 0.0
        self._stable: rules.Assessment | None = None
        self._prev_stable: rules.Assessment | None = None
        self._initial_action_pending = False
        self._initial_stable_since = 0.0

    def run(self) -> None:
        period = 1.0 / max(self.cfg.decision_hz, 0.2)
        log.info("decision loop running at %.1f Hz", 1 / period)
        while True:
            started = time.monotonic()
            try:
                self.tick(started)
            except Exception:
                log.exception("decision tick failed")
            time.sleep(max(0.0, period - (time.monotonic() - started)))

    def tick(self, now: float) -> rules.Assessment:
        sensor = self.store.sensor()
        age = sensor.get("age_s")
        stale = age is None or age > self.cfg.th.sensor_stale_s
        ml = self.ml.predict(sensor) if (self.ml and not stale) else None
        seq = sensor.get("seq")
        if seq is not None and seq != self._last_heat_seq:
            self._last_heat_seq = seq
            try:
                temp = float(sensor.get("temperature"))
            except (TypeError, ValueError):
                temp = None
            try:
                humidity = float(sensor.get("humidity"))
            except (TypeError, ValueError):
                humidity = None
            if temp is not None:
                self._heat_samples.append((now, temp, humidity))

        while self._heat_samples and now - self._heat_samples[0][0] > self.cfg.heat_window_s:
            self._heat_samples.popleft()
        heat_temp = None
        heat_hum = None
        if self._heat_samples:
            heat_temp = sum(sample[1] for sample in self._heat_samples) / len(self._heat_samples)
            humidity_values = [sample[2] for sample in self._heat_samples if sample[2] is not None]
            if humidity_values:
                heat_hum = sum(humidity_values) / len(humidity_values)
        active_keys = set(self._stable.keys) if self._stable else set()
        a = rules.evaluate(
            sensor, self.store.cv(), self.cfg.th, ml=ml, sensor_stale=stale,
            heat_temp=heat_temp, heat_hum=heat_hum, active_keys=active_keys,
        )
        changed = self._advance(a, now)
        stable = self._stable
        if stable is None:
            raise RuntimeError("decision engine failed to initialize stable assessment")

        initial_activation = (
            self._initial_action_pending
            and not changed
            and now - self._initial_stable_since >= self.cfg.event_hold_s
        )
        defer_initial = False
        if changed and self._prev_stable is None and stable.risk != "LOW":
            defer_initial = now - self._initial_stable_since < self.cfg.event_hold_s
            self._initial_action_pending = defer_initial
            initial_activation = False
        elif changed:
            self._initial_action_pending = False
        if initial_activation:
            self._initial_action_pending = False

        clear_in_s = None
        if (
            self._cand_sig is not None
            and rules.RANK[a.risk] < rules.RANK[stable.risk]
        ):
            clear_in_s = round(max(0.0, self.cfg.clear_delay_s - (now - self._cand_since)), 1)
        self.store.set_decision({
            **stable.to_dict(),
            "candidate_risk": a.risk,
            "clear_in_s": clear_in_s,
            "ml": ml,
            "ts": datetime.now().isoformat(timespec="seconds"),
        })

        if (changed and not defer_initial) or initial_activation:
            previous = self._prev_stable if changed else None
            self._on_change(stable, previous, now)
        elif not defer_initial and stable.risk == "LOW":
            self._record_low(now)
        elif not defer_initial:
            self._speak(stable, now)
            self._record_repeat(stable, now)
        return stable

    def _advance(self, a: rules.Assessment, now: float) -> bool:
        if self._stable is None:
            self._stable = a
            self._initial_action_pending = a.risk != "LOW"
            self._initial_stable_since = now
            return True
        if a.signature == self._stable.signature:
            self._stable = a
            self._cand_sig = None
            return False
        if a.signature != self._cand_sig:
            self._cand_sig, self._cand_since = a.signature, now
        downgrade = rules.RANK[a.risk] < rules.RANK[self._stable.risk]
        wait = self.cfg.clear_delay_s if downgrade else self.cfg.event_hold_s
        if now - self._cand_since >= wait:
            self._prev_stable = self._stable
            self._stable, self._cand_sig = a, None
            return True
        return False

    def _due(self, key: str, cooldown: float, now: float) -> bool:
        if now - self._timers.get(key, float("-inf")) >= cooldown:
            self._timers[key] = now
            return True
        return False

    def _speak(self, a, now: float) -> None:
        if a.tts_key and self._due("tts:" + a.tts_key, self.cfg.tts_cooldown_s, now):
            self.tts.say(a.tts_text)
            self.store.set_last_spoken(a.tts_key, a.tts_text)

    def _on_change(self, a: rules.Assessment, previous: rules.Assessment | None, now: float) -> None:
        if a.risk == "LOW":
            if previous is not None and previous.risk != "LOW":
                self.db.log_alert("RISK_CLEARED", "Back to LOW. " + a.message)
                self.db.log_decision(a)
                self._timers["log:LOW"] = now
            else:
                self._record_low(now)
            return

        self._timers["event:" + a.signature] = now
        details = a.message + (" | " + "; ".join(a.reasons) if a.reasons else "")
        self.db.log_alert("RISK_" + a.risk, details)
        self.db.log_decision(a)
        if a.tier >= 3:
            self.notifier.supervisor(a)
        if a.tier >= 4:
            self.node.send("ALERT")
        if self.llm:
            self.llm.explain_async(a)
        self._speak(a, now)

    def _record_low(self, now: float) -> None:
        if self._due("log:LOW", self.cfg.low_log_every_s, now):
            self.db.log_decision(self._stable)

    def _record_repeat(self, a: rules.Assessment, now: float) -> None:
        key = "event:" + a.signature
        cooldown = self.cfg.medium_cooldown_s if a.risk == "MEDIUM" else self.cfg.high_cooldown_s
        if not self._due(key, cooldown, now):
            return
        details = a.message + (" | " + "; ".join(a.reasons) if a.reasons else "")
        self.db.log_alert("RISK_" + a.risk, details)
        self.db.log_decision(a)
