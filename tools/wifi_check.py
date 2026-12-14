import argparse
import sys
import time

import requests

BASE = "http://127.0.0.1:5000"


def state():
    return requests.get(BASE + "/api/state", timeout=5).json()


def net(s):
    return (s or {}).get("network") or {}


def live(s):
    return net(s).get("live") or {}


def lan_alive(s):
    return bool((((s.get("comm") or {}).get("sources") or {}).get("lan") or {}).get("alive"))


def watch(seconds, until):
    t0 = time.monotonic()
    last_seq, last_change, max_gap = None, t0, 0.0
    while time.monotonic() - t0 < seconds:
        try:
            s = state()
        except requests.RequestException:
            time.sleep(0.5)
            continue
        now = time.monotonic()
        seq = (s.get("sensor") or {}).get("seq")
        if seq != last_seq:
            if last_seq is not None:
                max_gap = max(max_gap, now - last_change)
            last_seq, last_change = seq, now
        if until(s):
            return now - t0, max(max_gap, now - last_change), s
        time.sleep(0.5)
    return None, max(max_gap, time.monotonic() - last_change), None


def auto():
    requests.post(BASE + "/api/wifi", json={"action": "refresh"}, timeout=5)
    found, _, _ = watch(30, lambda s: live(s).get("lapsrc") == "beacon" and lan_alive(s))
    s = state()
    beacon = net(s).get("beacon") or {}
    print("beacon:", {"sent": beacon.get("sent"), "targets": len(beacon.get("targets") or []), "error": beacon.get("last_error")})
    print("xiao:", {k: live(s).get(k) for k in ("wst", "rssi", "lap", "lapsrc", "roam", "wsw", "portal")})
    print("saved network count:", len(net(s).get("saved") or []))
    checks = [
        ("beacon sending", (beacon.get("sent") or 0) > 0),
        ("xiao connected", live(s).get("wst") == "connected"),
        ("laptop auto-found by beacon", found is not None),
        ("LAN alive", lan_alive(s)),
        ("saved list read", len(net(s).get("saved") or []) >= 1),
    ]
    for name, good in checks:
        print(("PASS " if good else "FAIL ") + name)
    ok = all(good for _, good in checks)
    print("WIFI AUTO CHECK", "PASS" if ok else "FAIL")
    return ok


def hotspot_off():
    home = live(state()).get("ssid")
    print(f"XIAO is on '{home}'. The laptop must also have Bon's or Hazim's hotspot saved and that hotspot must be ON.")
    input(f"Turn OFF '{home}' now, then press Enter...")
    t_join, gap1, _ = watch(120, lambda s: live(s).get("wst") == "connected" and live(s).get("ssid") not in (None, "", home))
    print("XIAO joined another hotspot after:", None if t_join is None else round(t_join, 1), "s")
    t_lan, gap2, _ = watch(120, lan_alive)
    print("LAN back after a further:", None if t_lan is None else round(t_lan, 1), "s | longest data gap:", round(max(gap1, gap2), 1), "s")
    ok = t_join is not None and t_join <= 30 and t_lan is not None
    print("HOTSPOT OFF TEST", "PASS" if ok else "FAIL", "(with USB the gap stays near 2 s; without USB expect up to ~20 s)")
    return ok


def follow():
    home = live(state()).get("ssid")
    input(f"XIAO is on '{home}'. Keep '{home}' ON, move only the LAPTOP to Bon's or Hazim's hotspot, then press Enter...")
    t, _, _ = watch(150, lambda s: live(s).get("ssid") not in (None, "", home) and lan_alive(s))
    print("XIAO followed the laptop after:", None if t is None else round(t, 1), "s")
    ok = t is not None and t <= 90
    print("FOLLOW TEST", "PASS" if ok else "FAIL")
    return ok


def portal():
    input("Keep the XIAO on USB. Turn OFF every saved hotspot (yours, Bon's, Hazim's), then press Enter...")
    t_open, _, s = watch(90, lambda s: live(s).get("portal") in (1, True))
    ap = ((net(s).get("status") or {}).get("ap")) if s else None
    print("setup page opened after:", None if t_open is None else round(t_open, 1), "s | network:", ap)
    if t_open is None:
        print("PORTAL TEST FAIL")
        return False
    input(f"On your phone join '{ap}' (password = SETUP_AP_PASS). Check the WASP setup page opens (or browse to 192.168.4.1). Do NOT save. Press Enter...")
    t_close, _, _ = watch(240, lambda s: live(s).get("portal") in (0, False))
    print("setup page closed by itself after:", None if t_close is None else round(t_close, 1), "s")
    input("Turn your own hotspot back ON, then press Enter...")
    t_back, _, _ = watch(240, lambda s: live(s).get("wst") == "connected")
    print("reconnected after:", None if t_back is None else round(t_back, 1), "s")
    ok = t_open <= 60 and t_close is not None and t_back is not None
    print("PORTAL TEST", "PASS" if ok else "FAIL")
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hotspot-off", action="store_true")
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--portal", action="store_true")
    parser.add_argument("--auto", action="store_true")
    args = parser.parse_args()
    if args.hotspot_off:
        ok = hotspot_off()
    elif args.follow:
        ok = follow()
    elif args.portal:
        ok = portal()
    else:
        ok = auto()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
