"""Feature maths shared by training and the XIAO firmware (wasp_ml.h mirrors this file).

The models run on a 10 s step. History is a ring of the last HIST steps of
temperature, humidity and gas; index 0 is the newest step.
"""
import numpy as np

STEP_S = 10
HIST = 31
HORIZON = 30
BASE = range(1, 31)
ANOM_NAMES = ["gas_dev", "gas_d30s", "temp_dev", "hum_dev", "temp_d1m", "hum_d1m"]
HEAT_NAMES = ["hi", "hi_d1m", "hi_d3m", "hi_d5m", "temp", "hum"]
GAS_NAMES = ["gas", "gas_d30s", "gas_d2m", "gas_d5m", "gas_dev"]


def heat_index(t_c, rh):
    t = np.asarray(t_c, dtype=float) * 9 / 5 + 32
    rh = np.asarray(rh, dtype=float)
    simple = 0.5 * (t + 61.0 + (t - 68.0) * 1.2 + rh * 0.094)
    full = (-42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh
            - 0.00683783 * t * t - 0.05481717 * rh * rh + 0.00122874 * t * t * rh
            + 0.00085282 * t * rh * rh - 0.00000199 * t * t * rh * rh)
    low = (rh < 13) & (t >= 80) & (t <= 112)
    full = np.where(low, full - ((13 - rh) / 4) * np.sqrt(np.clip(17 - np.abs(t - 95), 0, None) / 17), full)
    high = (rh > 85) & (t >= 80) & (t <= 87)
    full = np.where(high, full + ((rh - 85) / 10) * ((87 - t) / 5), full)
    hi = np.where((simple + t) / 2 < 80, simple, full)
    return (hi - 32) * 5 / 9


def _lag(x, k):
    out = np.full_like(x, np.nan)
    out[k:] = x[:-k]
    return out


def _base_mean(x):
    return np.mean(np.stack([_lag(x, k) for k in BASE]), axis=0)


def build(temp, hum, gas):
    """Feature matrices for a whole series at 10 s steps. Rows without full history are NaN."""
    temp, hum, gas = (np.asarray(a, dtype=float) for a in (temp, hum, gas))
    hi = heat_index(temp, hum)
    gas_dev = gas - _base_mean(gas)
    anom = np.column_stack([gas_dev, gas - _lag(gas, 3), temp - _base_mean(temp), hum - _base_mean(hum),
                            temp - _lag(temp, 6), hum - _lag(hum, 6)])
    heat = np.column_stack([hi, hi - _lag(hi, 6), hi - _lag(hi, 18), hi - _lag(hi, 30), temp, hum])
    gasf = np.column_stack([gas, gas - _lag(gas, 3), gas - _lag(gas, 12), gas - _lag(gas, 30), gas_dev])
    return {"hi": hi, "anom": anom, "heat": heat, "gas": gasf}


def targets(hi, gas):
    hi_t = np.full_like(hi, np.nan)
    gas_t = np.full_like(gas, np.nan, dtype=float)
    hi_t[:-HORIZON] = hi[HORIZON:] - hi[:-HORIZON]
    gas_t[:-HORIZON] = gas[HORIZON:] - gas[:-HORIZON]
    return hi_t, gas_t
