import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))

import features as F  # noqa: E402
import simulate  # noqa: E402
from wasp.decision.rules import heat_index_c  # noqa: E402

HEADER = ROOT / "firmware" / "xiao_sensor_node" / "src" / "wasp_ml_model.h"


def load_header():
    text = HEADER.read_text(encoding="utf-8")

    def floats(name):
        body = re.search(name + r"\[\d*\] = \{(.*?)\};", text, re.S).group(1)
        return np.array([float(v.rstrip("f")) for v in re.findall(r"-?[\d.]+(?:e[-+]?\d+)?f", body)])

    def forest(name):
        roots = [int(v) for v in re.search(f"WASP_{name}_ROOTS\\[\\] = {{(.*?)}};", text, re.S).group(1).split(",")]
        body = re.search(f"WASP_{name}_NODES\\[\\] = {{(.*?)}};", text, re.S).group(1)
        nodes = [(int(f), float(v.rstrip("f")), int(lft), int(r))
                 for f, v, lft, r in re.findall(r"\{(-?\d+),([^,]+),(-?\d+),(-?\d+)\}", body)]
        return roots, nodes

    threshold = float(re.search(r"WASP_ANOM_THRESHOLD = ([^;]+);", text).group(1).rstrip("f"))
    return floats("WASP_ANOM_MEAN"), floats("WASP_ANOM_PREC").reshape(6, 6), threshold, forest("HEAT"), forest("GAS")


def run_forest(forest, x):
    roots, nodes = forest
    total = 0.0
    for i in roots:
        while nodes[i][0] >= 0:
            f, v, left, right = nodes[i]
            i = left if x[f] <= v else right
        total += nodes[i][1]
    return total / len(roots)


def test_heat_index_matches_the_rulebook():
    for t, rh in [(25, 60), (30, 70), (34.6, 52), (28, 95), (35, 10)]:
        assert round(float(F.heat_index(t, rh)), 1) == heat_index_c(t, rh)


def test_simulated_days_look_like_kuala_lumpur():
    d = simulate.site_days(days=3, seed=1)
    hour = (d["t"] % 86400) / 3600
    dawn, afternoon = (hour >= 5) & (hour < 7), (hour >= 14) & (hour < 16)
    assert 22 < d["temp"][dawn].mean() < 26 and d["hum"][dawn].mean() > 88
    assert 30 < d["temp"][afternoon].mean() < 36 and d["hum"][afternoon].mean() < 70
    assert set(d["event"]) - {""} <= set(simulate.EVENTS)


def test_replay_is_deterministic_and_hits_the_demo_beats():
    a, b = simulate.replay_series(), simulate.replay_series()
    assert np.array_equal(a["gas"], b["gas"]) and len(a["gas"]) == simulate.REPLAY_STEPS
    minute = (a["t"] - a["t"][0]) / 60
    hi = F.heat_index(a["temp"], a["hum"])
    assert 100 < minute[np.argmax(hi > 39.4)] < 115
    assert 170 < minute[np.argmax(a["gas"] > 2250)] < 180
    assert a["gas"][(minute > 40) & (minute < 60)].max() < 2250


def test_exported_models_warn_before_the_rules_on_the_replay():
    mean, prec, threshold, heat, gas = load_header()
    r = simulate.replay_series()
    f = F.build(r["temp"], r["hum"], r["gas"])
    minute = (r["t"] - r["t"][0]) / 60
    ok = ~np.isnan(f["anom"]).any(axis=1)
    d = np.nan_to_num(f["anom"]) - mean
    score = np.einsum("ij,jk,ik->i", d, prec, d)
    over = ok & (score > threshold)
    assert over[(minute >= 40) & (minute < 50)].any()
    assert over[(minute >= 10) & (minute < 20)].any()
    assert not over[(minute >= 90) & (minute < 135)].any()
    hi5 = np.array([f["hi"][i] + run_forest(heat, f["heat"][i]) if ok[i] else np.nan for i in range(len(minute))])
    g5 = np.array([r["gas"][i] + run_forest(gas, f["gas"][i]) if ok[i] else np.nan for i in range(len(minute))])
    assert minute[np.argmax(hi5 > 39.4)] < minute[np.argmax(f["hi"] > 39.4)]
    assert minute[np.argmax(g5 > 2250)] < minute[np.argmax(r["gas"] > 2250)]
