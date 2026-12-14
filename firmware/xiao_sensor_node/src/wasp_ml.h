// WASP edge ML: anomaly score + 5 min heat index and gas forecasts, all on the XIAO.
// Mirrors ml/features.py and ml/simulate.py (replay). The rules on the laptop still make every decision.
#pragma once
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "wasp_ml_model.h"

#define WASP_ML_HIST 31
#define WASP_ML_FLAG_ON 2
#define WASP_ML_FLAG_OFF 6
#define WASP_REPLAY_START_S (11 * 3600)
#define WASP_REPLAY_STEPS 1440

struct WaspMl {
  float temp[WASP_ML_HIST];
  float hum[WASP_ML_HIST];
  float gas[WASP_ML_HIST];
  int head;
  int count;
  int runOn;
  int runOff;
  bool ready;
  bool flag;
  float score;
  float hi;
  float hi5;
  float gas5;
};

inline void waspMlReset(WaspMl& m) {
  memset(&m, 0, sizeof(m));
}

inline float waspHeatIndex(float tc, float rh) {
  float t = tc * 9.0f / 5.0f + 32.0f;
  float simple = 0.5f * (t + 61.0f + (t - 68.0f) * 1.2f + rh * 0.094f);
  float hi = simple;
  if ((simple + t) / 2.0f >= 80.0f) {
    hi = -42.379f + 2.04901523f * t + 10.14333127f * rh - 0.22475541f * t * rh
         - 0.00683783f * t * t - 0.05481717f * rh * rh + 0.00122874f * t * t * rh
         + 0.00085282f * t * rh * rh - 0.00000199f * t * t * rh * rh;
    if (rh < 13.0f && t >= 80.0f && t <= 112.0f) {
      float k = 17.0f - fabsf(t - 95.0f);
      hi -= ((13.0f - rh) / 4.0f) * sqrtf((k > 0.0f ? k : 0.0f) / 17.0f);
    } else if (rh > 85.0f && t >= 80.0f && t <= 87.0f) {
      hi += ((rh - 85.0f) / 10.0f) * ((87.0f - t) / 5.0f);
    }
  }
  return (hi - 32.0f) * 5.0f / 9.0f;
}

inline int waspAt(const WaspMl& m, int k) {
  return (m.head - k + WASP_ML_HIST) % WASP_ML_HIST;
}

inline float waspBaseMean(const WaspMl& m, const float* v) {
  float sum = 0.0f;
  for (int k = 1; k < WASP_ML_HIST; ++k) sum += v[waspAt(m, k)];
  return sum / (WASP_ML_HIST - 1);
}

inline float waspForest(const WaspNode* nodes, const uint16_t* roots, int trees, const float* x) {
  float sum = 0.0f;
  for (int t = 0; t < trees; ++t) {
    int i = roots[t];
    while (nodes[i].f >= 0) i = x[nodes[i].f] <= nodes[i].v ? nodes[i].l : nodes[i].r;
    sum += nodes[i].v;
  }
  return sum / trees;
}

inline void waspMlPush(WaspMl& m, float temp, float hum, float gas) {
  m.head = (m.head + 1) % WASP_ML_HIST;
  m.temp[m.head] = temp;
  m.hum[m.head] = hum;
  m.gas[m.head] = gas;
  if (m.count < WASP_ML_HIST) ++m.count;
  m.hi = waspHeatIndex(temp, hum);
  m.ready = m.count >= WASP_ML_HIST;
  if (!m.ready) return;

  const float t0 = temp, h0 = hum, g0 = gas;
  const float gasDev = g0 - waspBaseMean(m, m.gas);
  const float a[WASP_ANOM_N] = {
    gasDev, g0 - m.gas[waspAt(m, 3)], t0 - waspBaseMean(m, m.temp), h0 - waspBaseMean(m, m.hum),
    t0 - m.temp[waspAt(m, 6)], h0 - m.hum[waspAt(m, 6)],
  };
  float d[WASP_ANOM_N];
  for (int i = 0; i < WASP_ANOM_N; ++i) d[i] = a[i] - WASP_ANOM_MEAN[i];
  float score = 0.0f;
  for (int i = 0; i < WASP_ANOM_N; ++i) {
    float row = 0.0f;
    for (int j = 0; j < WASP_ANOM_N; ++j) row += WASP_ANOM_PREC[i * WASP_ANOM_N + j] * d[j];
    score += d[i] * row;
  }
  m.score = score;
  if (score > WASP_ANOM_THRESHOLD) { ++m.runOn; m.runOff = 0; } else { ++m.runOff; m.runOn = 0; }
  if (!m.flag && m.runOn >= WASP_ML_FLAG_ON) m.flag = true;
  else if (m.flag && m.runOff >= WASP_ML_FLAG_OFF) m.flag = false;

  auto hiAt = [&](int k) { int i = waspAt(m, k); return waspHeatIndex(m.temp[i], m.hum[i]); };
  const float hi0 = m.hi;
  const float h[6] = {hi0, hi0 - hiAt(6), hi0 - hiAt(18), hi0 - hiAt(30), t0, h0};
  m.hi5 = hi0 + waspForest(WASP_HEAT_NODES, WASP_HEAT_ROOTS, WASP_HEAT_TREES, h);
  const float g[5] = {g0, g0 - m.gas[waspAt(m, 3)], g0 - m.gas[waspAt(m, 12)], g0 - m.gas[waspAt(m, 30)], gasDev};
  m.gas5 = g0 + waspForest(WASP_GAS_NODES, WASP_GAS_ROOTS, WASP_GAS_TREES, g);
}

// ----- site replay (demo): 4 h of simulated site, 11:00 to 15:00, 10 s per step -----

struct WaspRng { uint32_t s; };

inline float waspUnit(WaspRng& r) {
  uint32_t x = r.s;
  x ^= x << 13;
  x ^= x >> 17;
  x ^= x << 5;
  r.s = x;
  return (float)((double)x / 4294967296.0);
}

inline float waspNoise(WaspRng& r) {
  return (waspUnit(r) + waspUnit(r) + waspUnit(r) + waspUnit(r) - 2.0f) * 1.732f;
}

inline float waspReplayTemp(float m) {
  static const float km[] = {0, 60, 90, 112, 180, 210, 220, 235, 240};
  static const float kv[] = {30.2f, 31.4f, 31.9f, 34.2f, 34.6f, 34.8f, 34.4f, 31.0f, 30.6f};
  for (int i = 1; i < 9; ++i) {
    if (m <= km[i]) return kv[i - 1] + (kv[i] - kv[i - 1]) * (m - km[i - 1]) / (km[i] - km[i - 1]);
  }
  return kv[8];
}

inline void waspReplayPoint(int step, WaspRng& r, float& temp, float& hum, int& gas) {
  const float m = step * 10.0f / 60.0f;
  float t = waspReplayTemp(m);
  float dew = 23.0f + (m >= 220.0f ? fminf(1.0f, (m - 220.0f) / 10.0f) : 0.0f);
  float steam = 0.0f;
  if (m >= 10.0f && m < 25.0f) {
    float x = m - 10.0f;
    steam = fminf(1.0f, x / 0.7f) * (x < 3.0f ? 1.0f : expf(-(x - 3.0f) / 3.0f));
  }
  t += 0.2f * steam;
  const float a = 17.625f, b = 243.04f;
  float h = 100.0f * expf(a * dew / (b + dew)) / expf(a * t / (b + t)) + 12.0f * steam;
  float g = 1300.0f + 4.0f * (h - 65.0f);
  if (m >= 40.0f && m < 80.0f) {
    float x = m - 40.0f;
    g += 700.0f * fminf(1.0f, x / 1.0f) * expf(-fmaxf(0.0f, x - 1.0f) / 4.0f);
  }
  if (m >= 140.0f && m < 180.0f) g += 28.0f * (m - 140.0f);
  else if (m >= 180.0f && m < 230.0f) g += 1120.0f * expf(-(m - 180.0f) / 6.0f);
  t += 0.08f * waspNoise(r);
  h += 0.3f * waspNoise(r);
  g += 6.0f * waspNoise(r);
  temp = roundf(t * 10.0f) / 10.0f;
  hum = roundf(fminf(98.0f, fmaxf(0.0f, h)) * 10.0f) / 10.0f;
  gas = (int)fminf(4095.0f, fmaxf(0.0f, roundf(g)));
}
