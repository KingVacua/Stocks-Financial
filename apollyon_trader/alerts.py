import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("alerts")

# Only these schemes can carry an alert. Plain http is allowed for a local receiver
# (localhost / 127.0.0.1) so a developer can test without TLS.
_ALLOWED_SCHEMES = ("https", "http")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")

# Events already attempted, keyed by destination and event identity. The key is
# recorded before delivery so a failure is not retried into a duplicate message.
_SENT_EVENTS = set()


def _usable_url(url):
    """Return (ok, reason) for a webhook URL without touching the network."""
    if not isinstance(url, str):
        return False, "url is not text"
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:  # malformed input such as "not a url"
        return False, "url is not parsable"
    if parsed.scheme not in _ALLOWED_SCHEMES:
        return False, "scheme not allowed"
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
        endpoint = url or os.getenv("ALERT_WEBHOOK_URL", "")
        if not isinstance(endpoint, str) or not endpoint.strip():
            log.warning("webhook missing; alert not sent")
            return False
        endpoint = endpoint.strip()
        ok, reason = _usable_url(endpoint)
        if not ok:
            log.error("webhook refused: %s", reason)
            return False

        key = (endpoint, str(level), str(event))
        if key in _SENT_EVENTS:
            log.warning("webhook skipped: duplicate event")
            return False
        _SENT_EVENTS.add(key)

        text = f"[{str(level).upper()}] {event}"
        payload = {"ts": time.time(), "level": level, "event": event,
                   "detail": detail or {}, "text": text, "content": text}
        req = urllib.request.Request(
            endpoint, json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status = getattr(r, "status", None)
            if isinstance(status, bool) or not isinstance(status, int):
                log.error("webhook failed: invalid response status")
                return False
            if not 200 <= status < 300:
                log.error("webhook failed: HTTP status %s", status)
                return False
            return True
    except urllib.error.HTTPError as exc:
        code = getattr(exc, "code", None)
        if isinstance(code, int) and not isinstance(code, bool):
            log.error("webhook failed: HTTP status %s", code)
        else:
            log.error("webhook failed: delivery error")
        return False
    except TimeoutError:
        log.error("webhook failed: timeout")
        return False
    except ConnectionError:
        log.error("webhook failed: connection error")
        return False
    except Exception:
        log.error("webhook failed: delivery error")
        return False
