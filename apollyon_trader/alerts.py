import json
import logging
import os
import time
import urllib.request

log = logging.getLogger("alerts")


def send_alert(level, event, detail=None, url=None, timeout=5):
    """POST a JSON alert to ALERT_WEBHOOK_URL. Never raises. Returns True on 2xx."""
    url = url or os.getenv("ALERT_WEBHOOK_URL", "")
    text = f"[{level.upper()}] {event}"
    payload = {"ts": time.time(), "level": level, "event": event,
               "detail": detail or {}, "text": text, "content": text}
    if not url:
        log.warning("no webhook configured: %s", payload)
        return False
    req = urllib.request.Request(url, json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except Exception as exc:
        log.error("webhook failed: %s", exc)
        return False
