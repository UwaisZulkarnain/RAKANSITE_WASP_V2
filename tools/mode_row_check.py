import os
from pathlib import Path

import requests
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
DEVICE_ID = "xiao-01"


def main():
    load_dotenv(ROOT / ".env")
    base_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    secret_key = os.getenv("SUPABASE_SECRET_KEY", "")
    if not secret_key.startswith("sb_secret_"):
        print("CLOUD_MODE_ROW_DISABLED")
        return 0
    if not base_url:
        print("CONFIG_ERROR missing Supabase URL")
        return 1

    endpoint = base_url + "/rest/v1/device_config"
    headers = {
        "apikey": secret_key,
        "Content-Type": "application/json",
    }
    params = {
        "device_id": "eq." + DEVICE_ID,
        "select": "device_id,mode,copy,rev",
        "limit": 1,
    }
    try:
        current = requests.get(endpoint, params=params, headers=headers, timeout=8)
        print("GET_BEFORE_HTTP {}".format(current.status_code))
        current.raise_for_status()
        rows = current.json()
        current_rev = rows[0].get("rev", 0) if rows else 0
        if not isinstance(current_rev, int) or current_rev < 0:
            raise ValueError("device_config rev must be a non-negative integer")
        payload = {
            "device_id": DEVICE_ID,
            "mode": "AUTO",
            "copy": False,
            "rev": current_rev + 1,
        }
        write_headers = dict(headers)
        write_headers["Prefer"] = "resolution=merge-duplicates,return=representation"
        upsert = requests.post(
            endpoint,
            params={"on_conflict": "device_id"},
            json=payload,
            headers=write_headers,
            timeout=8,
        )
        print("UPSERT_HTTP {}".format(upsert.status_code))
        upsert.raise_for_status()
        readback = requests.get(endpoint, params=params, headers=headers, timeout=8)
        print("GET_AFTER_HTTP {}".format(readback.status_code))
        readback.raise_for_status()
        rows = readback.json()
        if not rows:
            print("READBACK_ROW_MISSING")
            return 1
        row = rows[0]
        result = {
            key: row.get(key) for key in ("device_id", "mode", "copy", "rev")
        }
        print("READBACK_ROW {}".format(result))
        return 0 if result == payload else 1
    except (requests.RequestException, ValueError, KeyError) as exc:
        response = getattr(exc, "response", None)
        if response is not None:
            try:
                body = response.json()
            except ValueError:
                body = {}
            error_code = body.get("code") if isinstance(body, dict) else None
            print("REQUEST_FAILED_HTTP {} error_code={}".format(
                response.status_code, error_code or "unavailable"
            ))
        else:
            print("REQUEST_FAILED {}".format(type(exc).__name__))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
