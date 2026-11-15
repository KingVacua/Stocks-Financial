import os
from dataclasses import dataclass


def _f(name, default):
    return float(os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    alpaca_key: str
    alpaca_secret: str
    paper: bool
    allow_live: bool
    webhook_url: str
    risk_per_trade: float
    max_position_pct: float
    max_daily_loss_pct: float

    @classmethod
    def from_env(cls):
        return cls(
            alpaca_key=os.getenv("ALPACA_API_KEY", ""),
            alpaca_secret=os.getenv("ALPACA_API_SECRET", ""),
            paper=os.getenv("ALPACA_PAPER", "true").lower() != "false",
            allow_live=os.getenv("ALLOW_LIVE", "false").lower() == "true",
            webhook_url=os.getenv("ALERT_WEBHOOK_URL", ""),
            risk_per_trade=_f("RISK_PER_TRADE", "0.01"),
            max_position_pct=_f("MAX_POSITION_PCT", "0.10"),
            max_daily_loss_pct=_f("MAX_DAILY_LOSS_PCT", "0.02"),
        )
