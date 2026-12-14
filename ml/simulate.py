"""Simulated construction-site sensor data for WASP, at 10 s steps.

No real site data exists yet, so the days are built from published Kuala Lumpur
climate (about 23 C at dawn to 33 C mid-afternoon, about 96 % humidity in the
morning) plus a site layer (sun on the site, work hours) and the gas sensor
behaviour seen on our own MQ-2 (baseline around 1300 raw, small noise, reads
higher when the air is humid).

Hazard events are injected and labelled. Labels are only used to test the
models, never to train the anomaly model.

    python ml/simulate.py                 writes ml/data/site_days.csv (35 days)
    python ml/simulate.py --days 7 --seed 3 --out other.csv
    python ml/simulate.py --replay        writes ml/data/replay.csv (the XIAO demo script)
"""
import argparse
import math
from pathlib import Path

import numpy as np

STEP_S = 10
DAY_STEPS = 86400 // STEP_S
EVENTS = ("plume", "leak", "steam", "fault")


def dew_to_rh(temp, dew):
    a, b = 17.625, 243.04
    return 100 * np.exp(a * dew / (b + dew)) / np.exp(a * temp / (b + temp))


def diurnal(hours, t_min, t_max):
    """Coolest near 06:30, hottest near 14:30, smooth in between."""
    h = np.asarray(hours) % 24
    rise = (h >= 6.5) & (h < 14.5)
    phase = np.where(rise, (h - 6.5) / 8.0, ((h - 14.5) % 24) / 16.0)
    shape = np.where(rise, 0.5 - 0.5 * np.cos(np.pi * phase), 0.5 + 0.5 * np.cos(np.pi * phase))
    return t_min + (t_max - t_min) * shape


def site_day(rng, day):
    hours = np.arange(DAY_STEPS) * STEP_S / 3600.0
    kind = rng.choice(["sunny", "cloudy", "rainy"], p=[0.5, 0.3, 0.2])
    t_min = rng.normal(24.0, 0.6)
    t_max = rng.normal({"sunny": 32.8, "cloudy": 31.0, "rainy": 30.5}[kind], 0.7)
    temp = diurnal(hours, t_min, t_max)
    sun = np.clip(np.sin(np.pi * (hours - 7.0) / 12.0), 0, None) ** 1.5
    temp += {"sunny": 2.4, "cloudy": 1.0, "rainy": 0.8}[kind] * sun
    dew = rng.normal(23.2, 0.4) + 0.25 * np.cumsum(rng.normal(0, 0.01, DAY_STEPS))
    if kind == "rainy" or rng.random() < 0.25:
        start = rng.uniform(14.5, 17.5)
        drop = rng.uniform(2.5, 5.0)
        rain = np.clip((hours - start) / 0.3, 0, 1) * np.exp(-np.clip(hours - start - 0.3, 0, None) / 1.8)
        temp -= drop * rain
        dew += 0.6 * rain
    for _ in range(rng.integers(0, 4)):
        start, up, hold = rng.uniform(9.5, 15.0), rng.uniform(0.2, 0.45), rng.uniform(0.4, 1.5)
        amp = rng.uniform(1.0, 2.6) * rng.choice([1, -1], p=[0.6, 0.4])
        rise = np.clip((hours - start) / up, 0, 1)
        fall = np.clip((hours - start - up - hold) / 0.35, 0, 1)
        temp += amp * (rise - fall)
    temp += np.cumsum(rng.normal(0, 0.004, DAY_STEPS))
    hum = np.clip(dew_to_rh(temp, dew), 30, 98)
    gas_base = rng.normal(1300, 60) + 4.0 * (hum - 75) + np.cumsum(rng.normal(0, 0.35, DAY_STEPS))
    gas = gas_base.copy()
    work = ((hours >= 8) & (hours < 12)) | ((hours >= 13) & (hours < 17))
    motion = (rng.random(DAY_STEPS) < np.where(work, 0.7, 0.04)).astype(int)
    label = np.zeros(DAY_STEPS, dtype=object)
    label[:] = ""
    for _ in range(rng.integers(2, 6)):
        kind_e = rng.choice(EVENTS, p=[0.4, 0.25, 0.2, 0.15])
        s = int(rng.uniform(8.0, 17.0) * 3600 / STEP_S)
        span = inject(rng, kind_e, s, gas, temp, hum)
        label[s:min(DAY_STEPS, s + span)] = kind_e
    temp = np.round(temp + rng.normal(0, 0.08, DAY_STEPS), 1)
    hum = np.round(np.clip(hum + rng.normal(0, 0.3, DAY_STEPS), 0, 100), 1)
    gas = np.clip(np.round(gas + rng.normal(0, 6, DAY_STEPS)), 0, 4095).astype(int)
    t = day * 86400 + np.arange(DAY_STEPS) * STEP_S
    return {"t": t, "day": np.full(DAY_STEPS, day), "temp": temp, "hum": hum, "gas": gas,
            "motion": motion, "event": label}


def inject(rng, kind, s, gas, temp, hum):
    n = len(gas)
    k = np.arange(n - s)
    if kind == "plume":
        amp, rise, tau = rng.uniform(300, 1400), rng.uniform(2, 6), rng.uniform(12, 48)
        shape = np.clip(k / rise, 0, 1) * np.exp(-np.clip(k - rise, 0, None) / tau)
        flicker = np.exp(rng.normal(0, 0.15, len(k)))
        gas[s:] += amp * shape * flicker
        return int(rise + 3 * tau)
    if kind == "leak":
        rate, dur = rng.uniform(8, 30) / 6, int(rng.uniform(90, 360))
        ramp = np.where(k < dur, k * rate, dur * rate * np.exp(-(k - dur) / 60.0))
        gas[s:] += ramp
        return dur + 120
    if kind == "steam":
        amp, hold = rng.uniform(8, 18), int(rng.uniform(6, 24))
        shape = np.clip(k / 4, 0, 1) * np.where(k < hold, 1.0, np.exp(-(k - hold) / 18.0))
        hum[s:] = np.clip(hum[s:] + amp * shape, 0, 98)
        temp[s:] += rng.uniform(0.5, 1.5) * shape
        return hold + 54
    dur = int(rng.uniform(12, 60))
    gas[s:s + dur] = 4095 if rng.random() < 0.6 else rng.uniform(0, 40)
    return dur


def site_days(days=35, seed=7):
    rng = np.random.default_rng(seed)
    parts = [site_day(rng, d) for d in range(days)]
    return {key: np.concatenate([p[key] for p in parts]) for key in parts[0]}


class XorShift:
    """Same PRNG as the firmware, so the replay is identical on both sides."""

    def __init__(self, seed=0x5EED1234):
        self.s = seed & 0xFFFFFFFF

    def unit(self):
        x = self.s
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        self.s = x & 0xFFFFFFFF
        return self.s / 4294967296.0

    def noise(self):
        return (self.unit() + self.unit() + self.unit() + self.unit() - 2.0) * 1.732


REPLAY_START_S = 11 * 3600
REPLAY_STEPS = 1440
REPLAY_TEMP = [(0, 30.2), (60, 31.4), (90, 31.9), (112, 34.2), (180, 34.6), (210, 34.8), (220, 34.4), (235, 31.0), (240, 30.6)]


def interp(points, m):
    for (m0, v0), (m1, v1) in zip(points, points[1:]):
        if m <= m1:
            return v0 + (v1 - v0) * (m - m0) / (m1 - m0)
    return points[-1][1]


def replay_point(step, rng):
    """One 10 s step of the 4 hour demo day (11:00 to 15:00). Mirrors waspReplayPoint() in wasp_ml.h."""
    m = step * STEP_S / 60.0
    temp = interp(REPLAY_TEMP, m)
    dew = 23.0 + (1.0 if m >= 220 else 0.0) * min(1.0, (m - 220) / 10.0)
    if 10 <= m < 25:
        x = m - 10
        steam = min(1.0, x / 0.7) * (1.0 if x < 3 else math.exp(-(x - 3) / 3.0))
    else:
        steam = 0.0
    temp += 0.2 * steam
    a, b = 17.625, 243.04
    hum = 100 * math.exp(a * dew / (b + dew)) / math.exp(a * temp / (b + temp)) + 12.0 * steam
    gas = 1300 + 4.0 * (hum - 65)
    if 40 <= m < 80:
        x = m - 40
        gas += 700 * min(1.0, x / 1.0) * math.exp(-max(0.0, x - 1.0) / 4.0)
    if 140 <= m < 180:
        gas += 28 * (m - 140)
    elif 180 <= m < 230:
        gas += 1120 * math.exp(-(m - 180) / 6.0)
    temp += 0.08 * rng.noise()
    hum += 0.3 * rng.noise()
    gas += 6 * rng.noise()
    return round(temp, 1), round(min(98.0, max(0.0, hum)), 1), int(min(4095, max(0, round(gas))))


def replay_series():
    rng = XorShift()
    rows = [replay_point(i, rng) for i in range(REPLAY_STEPS)]
    temp, hum, gas = (np.array(c) for c in zip(*rows))
    return {"t": REPLAY_START_S + np.arange(REPLAY_STEPS) * STEP_S, "temp": temp, "hum": hum, "gas": gas}


def save_csv(data, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(data)
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(",".join(keys) + "\n")
        for row in zip(*(data[k] for k in keys)):
            f.write(",".join(str(v) for v in row) + "\n")
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=35)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=None)
    ap.add_argument("--replay", action="store_true")
    a = ap.parse_args()
    here = Path(__file__).resolve().parent
    if a.replay:
        path = save_csv(replay_series(), a.out or here / "data" / "replay.csv")
    else:
        path = save_csv(site_days(a.days, a.seed), a.out or here / "data" / "site_days.csv")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
