import math
import os
from dataclasses import dataclass


class ConfigError(ValueError):
    """A bad setting, reported as one plain line naming that setting."""

    def __init__(self, setting, message):
        self.setting = setting
        super().__init__(f"{setting}: {message}")


_PLACEHOLDER_EXACT = {
    "api_key", "api_secret", "api-key", "api-secret",
    "placeholder", "changeme", "change_me", "change-me",
    "todo", "fixme", "...",
}
_PLACEHOLDER_MARKERS = (
    "your", "placeholder", "changeme", "change_me", "change-me",
    "replace", "todo", "fixme",
    "insert_", "insert-", "enter_", "enter-", "put_", "put-",
    "api_key_here", "api-key-here", "secret_here", "secret-here",
)


def _looks_placeholder(value):
    low = value.strip().lower()
    if not low:
        return False
    if low in _PLACEHOLDER_EXACT:
        return True
    if low.startswith("<") and low.endswith(">"):
        return True
    if any(marker in low for marker in _PLACEHOLDER_MARKERS):
        return True
    if low.startswith("example") or "example_" in low or "example-" in low:
        return True
    if set(low) <= set("x*.-_"):
        return True
    return False


def _bad(setting, message):
    raise ConfigError(setting, message)


def _required_secret(setting, raw):
    if raw is None or raw == "":
        _bad(setting, "is required (set it or leave both Alpaca keys empty for dry run)")
    if not isinstance(raw, str):
        _bad(setting, "must be text")
    if raw != raw.strip():
        if not raw.strip():
            _bad(setting, "must not be empty or whitespace")
        _bad(setting, "must not have leading or trailing whitespace")
    if _looks_placeholder(raw):
        _bad(setting, "looks like a placeholder, not a real key")
    return raw


def _bool_env(setting, default):
    raw = os.getenv(setting)
    if raw is None:
        return default
    if not isinstance(raw, str) or raw == "" or raw != raw.strip():
        _bad(setting, "must be exactly true or false")
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    _bad(setting, "must be exactly true or false")


def _float_env(setting, default):
    raw = os.getenv(setting)
    if raw is None:
        return default
    if not isinstance(raw, str) or raw == "" or raw != raw.strip():
        _bad(setting, "must be a number")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        _bad(setting, "must be a number")
    if not math.isfinite(value):
        _bad(setting, "must be a finite number")
    return value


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

    def __post_init__(self):
        if not isinstance(self.alpaca_key, str):
            _bad("ALPACA_API_KEY", "must be text")
        if not isinstance(self.alpaca_secret, str):
            _bad("ALPACA_API_SECRET", "must be text")
        if self.alpaca_key == "" and self.alpaca_secret == "":
            pass  # explicit dry-run configuration
        else:
            for name, value in (
                ("ALPACA_API_KEY", self.alpaca_key),
                ("ALPACA_API_SECRET", self.alpaca_secret),
            ):
                if value == "":
                    _bad(name, "is required")
                if value != value.strip():
                    if not value.strip():
                        _bad(name, "must not be empty or whitespace")
                    _bad(name, "must not have leading or trailing whitespace")

        if not isinstance(self.paper, bool):
            _bad("ALPACA_PAPER", "must be true or false")
        if not isinstance(self.allow_live, bool):
            _bad("ALLOW_LIVE", "must be true or false")
        if not isinstance(self.webhook_url, str):
            _bad("ALERT_WEBHOOK_URL", "must be text")
        if self.webhook_url != self.webhook_url.strip():
            _bad("ALERT_WEBHOOK_URL", "must not be empty or contain surrounding whitespace")

        for name, value in (
            ("RISK_PER_TRADE", self.risk_per_trade),
            ("MAX_POSITION_PCT", self.max_position_pct),
            ("MAX_DAILY_LOSS_PCT", self.max_daily_loss_pct),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                _bad(name, "must be a number")
            try:
                finite = math.isfinite(value)
            except (OverflowError, TypeError, ValueError):
                finite = False
            if not finite:
                _bad(name, "must be a finite number")
            if value <= 0:
                _bad(name, "must be greater than zero")
            if value > 1:
                _bad(name, "must not exceed 1.0 (100%)")

    @classmethod
    def from_env(cls):
        raw_key = os.getenv("ALPACA_API_KEY")
        raw_secret = os.getenv("ALPACA_API_SECRET")
        if (raw_key is None and raw_secret is None) or (raw_key == "" and raw_secret == ""):
            key, secret = "", ""  # both empty/unset is the dry-run path
        else:
            key = _required_secret("ALPACA_API_KEY", raw_key)
            secret = _required_secret("ALPACA_API_SECRET", raw_secret)

        raw_webhook = os.getenv("ALERT_WEBHOOK_URL", "")
        if not isinstance(raw_webhook, str) or raw_webhook != raw_webhook.strip():
            _bad("ALERT_WEBHOOK_URL", "must not be empty or contain surrounding whitespace")

        paper = _bool_env("ALPACA_PAPER", True)
        allow_live = _bool_env("ALLOW_LIVE", False)
        settings = cls(
            alpaca_key=key,
            alpaca_secret=secret,
            paper=paper,
            allow_live=allow_live,
            webhook_url=raw_webhook,
            risk_per_trade=_float_env("RISK_PER_TRADE", 0.01),
            max_position_pct=_float_env("MAX_POSITION_PCT", 0.10),
            max_daily_loss_pct=_float_env("MAX_DAILY_LOSS_PCT", 0.02),
        )
        if not settings.paper and not settings.allow_live:
            _bad("ALLOW_LIVE", "live trading blocked; set ALLOW_LIVE=true only after the paper gate")
        return settings
