from collections import deque


class ItemSmoother:
    def __init__(self, frames=10, worn_ratio=0.4, ttl_s=3.0):
        self.frames, self.worn_ratio, self.ttl_s = frames, worn_ratio, ttl_s
        self._hist = {}

    def update(self, track_id, states, now):
        if track_id is None:
            return dict(states)
        entry = self._hist.setdefault(track_id, {"seen": now, "items": {}})
        entry["seen"] = now
        out = {}
        for item, state in states.items():
            if state == "na":
                out[item] = "na"
                continue
            dq = entry["items"].setdefault(item, deque(maxlen=self.frames))
            dq.append(state)
            visible = [s for s in dq if s in ("worn", "missing")]
            if len(visible) < max(2, len(dq) // 2):
                out[item] = "not_visible"
            elif sum(s == "worn" for s in visible) / len(visible) >= self.worn_ratio:
                out[item] = "worn"
            else:
                out[item] = "missing"
        return out

    def prune(self, now):
        for tid in [t for t, e in self._hist.items() if now - e["seen"] > self.ttl_s]:
            del self._hist[tid]
