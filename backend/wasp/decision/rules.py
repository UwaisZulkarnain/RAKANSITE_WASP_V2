from dataclasses import asdict, dataclass, field

RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
TIER = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
PRIMARY = ("helmet", "vest")
SECONDARY = ("goggles", "boots", "gloves")

TTS_TEXT = {
    "TTS_ENV_HEAT_GAS": "Perhatian! Suhu dan gas tinggi. Sila berehat dan periksa kawasan.",
    "TTS_ENV_GAS_HIGH": "Perhatian! Bacaan gas tinggi. Sila periksa pengudaraan.",
    "TTS_ENV_HEAT_HIGH": "Perhatian! Suhu sangat tinggi. Sila berehat.",
    "TTS_ENV_HUMID_HIGH": "Perhatian! Kelembapan tinggi. Sila minum air dan berehat jika perlu.",
}


@dataclass
class Part:
    risk: str
    message: str
    facts: list = field(default_factory=list)


@dataclass
class Assessment:
    risk: str
    tier: int
    message: str
    environment: Part
    vision: Part
    reasons: list
    keys: list
    signature: str
    tts_key: str | None
    tts_text: str | None
    missing_primary: list
    missing_secondary: list
    heat_index_c: float | None
    sensor_stale: bool
    camera_online: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _num(value):
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def heat_index_c(temp_c, rh):
    if temp_c is None:
        return None
    if rh is None:
        return temp_c
    t = temp_c * 9 / 5 + 32
    simple = 0.5 * (t + 61.0 + (t - 68.0) * 1.2 + rh * 0.094)
    if (simple + t) / 2 < 80:
        hi = simple
    else:
        hi = (-42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh
              - 0.00683783 * t * t - 0.05481717 * rh * rh + 0.00122874 * t * t * rh
              + 0.00085282 * t * rh * rh - 0.00000199 * t * t * rh * rh)
        if rh < 13 and 80 <= t <= 112:
            hi -= ((13 - rh) / 4) * ((17 - abs(t - 95)) / 17) ** 0.5
        elif rh > 85 and 80 <= t <= 87:
            hi += ((rh - 85) / 10) * ((87 - t) / 5)
    return round((hi - 32) * 5 / 9, 1)


def ppe_tts(missing_primary):
    names = ["Helmet" if m == "helmet" else "Harness" for m in missing_primary]
    key = "TTS_HIGH_" + "_".join(names)
    return key, f"Perhatian! {' dan '.join(names)} tidak dipakai. Sila pakai sekarang!"


def _max(*risks):
    return max(risks, key=lambda r: RANK[r])


def evaluate(
    sensor: dict,
    cv: dict,
    th,
    ml: dict | None = None,
    sensor_stale: bool = False,
    heat_temp=None,
    heat_hum=None,
    active_keys: set | None = None,
) -> Assessment:
    active_keys = active_keys or set()
    temp = _num(sensor.get("temperature"))
    hum = _num(sensor.get("humidity"))
    gas = _num(sensor.get("gas_raw"))
    smoothed_heat = heat_temp is not None
    hi = heat_index_c(_num(heat_temp) if smoothed_heat else temp,
                      _num(heat_hum) if smoothed_heat else hum)
    keys, reasons = [], []

    if sensor_stale:
        env = Part("LOW", "Sensor feed stale. Environment not assessed.", ["Feed stale"])
        heat_level, gas_high = 0, False
    else:
        heat_level = 0
        if hi is not None:
            heat_level = 3 if hi >= th.hi_very_high_c else 2 if hi >= th.hi_high_c else 1 if hi >= th.hi_moderate_c else 0
            heat_thresholds = {
                1: th.hi_moderate_c,
                2: th.hi_high_c,
                3: th.hi_very_high_c,
            }
            for previous_level in (3, 2, 1):
                if (
                    previous_level > heat_level
                    and f"heat{previous_level}" in active_keys
                    and hi >= heat_thresholds[previous_level] - th.hi_deadband_c
                ):
                    heat_level = previous_level
                    break
        gas_high = gas is not None and gas > th.gas_high
        gas_med = gas is not None and gas > th.gas_medium
        if gas is not None and "gas_high" in active_keys and gas >= th.gas_high - th.gas_deadband:
            gas_high = True
        elif (
            gas is not None
            and ("gas_med" in active_keys or "gas_high" in active_keys)
            and gas >= th.gas_medium - th.gas_deadband
        ):
            gas_med = True
        ml_anom = bool(ml and ml.get("anomaly"))
        if heat_level == 3 or (heat_level >= 2 and gas_high):
            env_risk = "CRITICAL"
        elif heat_level == 2 or gas_high:
            env_risk = "HIGH"
        elif heat_level == 1 or gas_med or ml_anom:
            env_risk = "MEDIUM"
        else:
            env_risk = "LOW"
        if heat_level:
            label = {1: "moderate", 2: "high", 3: "very high"}[heat_level]
            keys.append(f"heat{heat_level}")
            reasons.append(f"Heat index {hi:.1f}C ({label})")
        if gas_high:
            keys.append("gas_high")
            if gas > th.gas_high:
                reasons.append(f"Gas {int(gas)} above {th.gas_high}")
            else:
                reasons.append(
                    f"Gas {int(gas)} in high deadband (>= {th.gas_high - th.gas_deadband})"
                )
        elif gas_med:
            keys.append("gas_med")
            if gas > th.gas_medium:
                reasons.append(f"Gas {int(gas)} above {th.gas_medium}")
            else:
                reasons.append(
                    f"Gas {int(gas)} in medium deadband (>= {th.gas_medium - th.gas_deadband})"
                )
        if ml_anom:
            keys.append("ml")
            reasons.append(f"ML anomaly {ml.get('combined_score')}")
        env = Part(env_risk, "; ".join(reasons) + "." if reasons else "Heat index and gas within limits.", [
            f"Temp {temp:.1f}C" if temp is not None else "Temp n/a",
            f"Humidity {hum:.0f}%" if hum is not None else "Humidity n/a",
            (f"Heat index {hi:.1f}C (60 s avg)" if smoothed_heat else f"Heat index {hi:.1f}C")
            if hi is not None else "Heat index n/a",
            f"Gas {int(gas)}" if gas is not None else "Gas n/a",
        ])

    online = bool(cv.get("online"))
    persons = cv.get("persons") or []
    count = len(persons) if online else 0
    missing = [m for p in persons for m in p.get("missing", [])] if online else []
    mp = [m for m in PRIMARY if m in missing]
    ms = [m for m in SECONDARY if m in missing]
    move_back = online and any(p.get("vest_unverified") for p in persons)
    workers = "1 worker" if count == 1 else f"{count} workers"
    if not online:
        vision = Part("LOW", "Camera offline. PPE not assessed.", ["Camera offline"])
    elif count == 0:
        vision = Part("LOW", "No worker in view.", ["Workers 0"])
    elif mp:
        vision = Part("HIGH", f"{workers}; critical PPE missing: {', '.join(mp)}.", [f"Workers {count}"])
    elif ms or move_back:
        detail = f"secondary PPE missing: {', '.join(ms)}" if ms else "vest not verified, ask worker to step back"
        vision = Part("MEDIUM", f"{workers}; {detail}.", [f"Workers {count}"])
    else:
        vision = Part("LOW", f"{workers}; required PPE verified.", [f"Workers {count}"])
    for m in mp:
        keys.append(f"no_{m}")
        reasons.append(f"{m.capitalize()} missing")
    for m in ms:
        keys.append(f"no_{m}")
        reasons.append(f"{m.capitalize()} missing")
    if move_back and not ms:
        keys.append("vest_unverified")
        reasons.append("Vest not verified")

    risk = _max(env.risk, vision.risk)
    if env.risk in ("HIGH", "CRITICAL") and mp:
        risk = "CRITICAL"
    tts_key = None
    if not sensor_stale:
        if heat_level >= 2 and gas_high:
            tts_key = "TTS_ENV_HEAT_GAS"
        elif gas_high:
            tts_key = "TTS_ENV_GAS_HIGH"
        elif heat_level >= 2:
            tts_key = "TTS_ENV_HEAT_HIGH"
        elif heat_level == 1 and hum is not None and hum > th.humid_advice:
            tts_key = "TTS_ENV_HUMID_HIGH"
    tts_text = TTS_TEXT.get(tts_key) if tts_key else None
    if tts_key is None and mp:
        tts_key, tts_text = ppe_tts(mp)
    message = {
        "LOW": "No immediate action required. Continue monitoring.",
        "MEDIUM": "Correct the listed issue before it escalates.",
        "HIGH": "Supervisor attention required. Correct the hazard now.",
        "CRITICAL": "Stop work and escalate immediately.",
    }[risk]
    sorted_keys = sorted(keys)
    return Assessment(
        risk=risk, tier=TIER[risk], message=message, environment=env, vision=vision,
        reasons=reasons, keys=sorted_keys, signature=risk + "|" + ",".join(sorted_keys),
        tts_key=tts_key, tts_text=tts_text, missing_primary=mp, missing_secondary=ms,
        heat_index_c=hi, sensor_stale=sensor_stale, camera_online=online,
    )
