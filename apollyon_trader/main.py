import logging
import sys

from .alerts import send_alert
from .config import Settings

logging.basicConfig(level=logging.INFO)


def main():
    s = Settings.from_env()
    mode = "paper" if s.paper else "LIVE"
    send_alert("info", "startup", {"mode": mode}, url=s.webhook_url)
    if not s.alpaca_key:
        logging.info("no Alpaca keys set; dry run only")
        return 0
    from .alpaca_adapter import AlpacaBroker
    acct = AlpacaBroker(s).account()
    send_alert("info", "heartbeat", acct, url=s.webhook_url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
