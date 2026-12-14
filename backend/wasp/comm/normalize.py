from datetime import datetime


def normalize(data: dict) -> dict:
    gas = data.get("gas_raw", data.get("gas_level", data.get("air_quality")))
    return {
        "device_id": data.get("device_id"),
        "temperature": data.get("temperature"),
        "humidity": data.get("humidity"),
        "gas_raw": gas,
        "gas_mv": data.get("gas_mv"),
        "motion": 1 if data.get("motion") else 0,
        "dht_ok": data.get("dht_ok"),
        "node_alert": data.get("alert", 0),
        "uptime_s": data.get("uptime_s"),
        "boot_id": data.get("boot_id"),
        "seq": data.get("seq"),
        "rssi": data.get("rssi"),
        "ssid": data.get("ssid"),
        "wst": data.get("wst"),
        "lap": data.get("lap"),
        "lapsrc": data.get("lapsrc"),
        "roam": data.get("roam"),
        "wsw": data.get("wsw"),
        "portal": data.get("portal"),
        "ml_risk": data.get("ml_risk"),
        "mode": data.get("mode"),
        "copy": data.get("copy"),
        "mrev": data.get("mrev"),
        "cl_on": data.get("cl_on"),
        "cl_ok": data.get("cl_ok"),
        "cl_age": data.get("cl_age"),
        "last_update": datetime.now().strftime("%H:%M:%S"),
    }
