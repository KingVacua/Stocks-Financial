import json
import logging
import os
import time
import urllib.parse
import urllib.request

log = logging.getLogger("alerts")

# Only these schemes can carry an alert. Plain http is allowed for a local receiver
# (localhost / 127.0.0.1) so a developer can test without TLS.
_ALLOWED_SCHEMES = ("https", "http")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _usable_url(url):
    """Return (ok, reason) for a webhook URL without touching the network."""
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception as exc:  # malformed input such as "not a url"
        return False, f"unparsable url: {exc}"
    if parsed.scheme not in _ALLOWED_SCHEMES:
        return False, f"scheme not allowed: {parsed.scheme or '(none)'}"
    if not parsed.netloc:
        return False, "url has no host"
    if parsed.scheme == "http" and parsed.hostname not in _LOCAL_HOSTS:
        return False, "http is only allowed for a local receiver; use https"
    return True, "ok"


def send_alert(level, event, detail=None, url=None, timeout=5):
    """POST a JSON alert to ALERT_WEBHOOK_URL. Never raises. Returns True on 2xx.

    Every step sits inside the try block, so a bad URL, a bad payload or a dead host
    returns False instead of raising. `KillSwitch.trip` relies on this.
    """
    try:
        url = url or os.getenv("ALERT_WEBHOOK_URL", "")
        text = f"[{level.upper()}] {event}"
        payload = {"ts": time.time(), "level": level, "event": event,
                   "detail": detail or {}, "text": text, "content": text}
        if not url:
            log.warning("no webhook configured: %s", payload)
            return False
        ok, reason = _usable_url(url)
        if not ok:
            log.error("webhook refused (%s): %s", reason, url)
            return False
        req = urllib.request.Request(url, json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except Exception as exc:
        log.error("webhook failed: %s", exc)
        return False
