import logging
import sys

from .alerts import send_alert
from .config import ConfigError, Settings

logging.basicConfig(level=logging.INFO)


def _plain(message):
    print(message, file=sys.stderr)


def main():
    try:
        s = Settings.from_env()
    except ConfigError as exc:
        _plain(f"config error: {exc}")
        return 2
    except Exception:
        _plain("config error: invalid settings")
        return 2

    if not s.paper and not s.allow_live:
        _plain("config error: ALLOW_LIVE: live trading blocked; set ALLOW_LIVE=true after the paper gate")
        return 2

    mode = "paper" if s.paper else "LIVE"
    send_alert("info", "startup", {"mode": mode}, url=s.webhook_url)
    if not s.alpaca_key:
        logging.info("no Alpaca keys set; dry run only")
        return 0
    try:
        from .alpaca_adapter import AlpacaBroker
        acct = AlpacaBroker(s).account()
    except Exception:
        _plain("broker error: account request failed")
        return 1
    send_alert("info", "heartbeat", acct, url=s.webhook_url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
