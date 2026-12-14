# XIAO ESP32-S3 Sensor Node

| Sensor | Signal | GPIO | Board pin | Power |
|---|---|---:|---|---|
| DHT11/DHT22 | DATA | 2 | D1 | 3V3 |
| MQ-2 | AO | 1 | D0 | 5V |
| PIR | OUT | 7 | D8 | 5V |
| Status LED | LED | 21 | LED_BUILTIN | onboard |
| External status LED | LED | 9 | D10 | GND, active HIGH |
| Buzzer | - | -1 | not wired | - |

Wire the external status LED anode through a 220 to 330 ohm resistor to D10/GPIO9 and the cathode to GND.

- Solid: LAN is live.
- Slow blink: cloud is live and LAN is not live.
- Fast blink: serial-only, no Wi-Fi, or booting.
- Boot: triple blink, 150 ms on / 150 ms off.
- `LEDTEST`: solid 2 s, slow 4 s, fast 4 s, then automatic state.

MQ-2 AO is powered from 5 V and must not exceed 3.3 V at GPIO1. Use a 10k/20k divider if the measured idle or peak voltage exceeds 3100 mV.

## Communication tiers

- Copy `src/secrets.example.h` to `src/secrets.h` and set the Wi-Fi, Supabase, and LAN values.
- AUTO: LAN first, USB serial backup; cloud only when the Cloud copy box is ticked.
- LAN `/ingest` is the live path; stale samples older than 10 s are skipped rather than replayed.
- Cloud upload only happens when the dashboard Cloud copy box is ticked (AUTO or LAN) or in CLOUD mode. Nothing is sent to Supabase automatically. When the box is ticked, readings from that moment on are uploaded; older buffered readings are not.
- The serial JSON line is emitted every 2 s independently of network uploads.
- The ring buffer holds 300 samples; oldest samples are dropped only on overflow.
- Serial commands: `ALERT`, `STATUS`, `NOCLOUD`, `CLOUD`, `NOLAN`, and `LAN`.


## WiFi network manager

- The node tries up to three firmware networks plus five saved networks in NVS. A LAN success remembers the laptop address for that hotspot; the laptop beacon can update it automatically.
- If all saved networks stay unavailable for three scan rounds, the node opens the `WASP-SETUP` phone page for up to three minutes. `SETUP_AP_PASS` must be at least eight characters.
- Auto-switching is conservative: it looks for the laptop on another saved hotspot, or a stronger network after a sustained weak signal. `ROAM ON` / `ROAM OFF` persists the setting.
- Add `WIFI_SSID_2`, `WIFI_PASS_2`, `WIFI_SSID_3`, `WIFI_PASS_3`, and `SETUP_AP_PASS` in `secrets.h`; `BEACON_PORT` and `ROAM_DEFAULT` are optional.
- Serial commands: `WIFI`, `WIFIADD <ssid>|<pass>`, `WIFIDEL <ssid>`, `ROAM ON`, `ROAM OFF`, `SETUP`, `SETUP OFF`, and `SCAN`.
- LED double blink means the setup page is open.
