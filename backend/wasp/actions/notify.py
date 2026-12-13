import json
import logging
from datetime import datetime

log = logging.getLogger("wasp.notify")


class Notifier:
    def supervisor(self, a) -> None:
        payload = {
            "type": "WASP_ALERT",
            "risk_level": a.risk,
            "tier": a.tier,
            "message": a.message,
            "reasons": a.reasons,
            "timestamp": datetime.now().isoformat(),
            "missing_primary": a.missing_primary,
            "heat_index_c": a.heat_index_c,
        }
        log.info("[FLUTTER READY] " + json.dumps(payload))
