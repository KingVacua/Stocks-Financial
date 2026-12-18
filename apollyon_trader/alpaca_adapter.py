import math
import time
from collections import deque


class BrokerError(RuntimeError):
    """A broker failure with a safe, secret-free message."""


def _safe_detail(exc):
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ConnectionError):
        return "connection error"
    name = type(exc).__name__.lower()
    try:
        text = str(exc).lower()
    except Exception:
        text = ""
    if "timeout" in text or "timed out" in text:
        return "timeout"
    if "json" in text or "decode" in name or "expecting value" in text:
        return "invalid response"
    if any(word in text for word in (
        "connection", "reset", "refused", "unreachable", "dropped", "remote end",
    )):
        return "connection error"
    if any(word in text for word in ("status", "http", "401", "403", "500")):
        return "HTTP error"
    return name or "error"


def _positive_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


class RateLimiter:
    """Sliding window under Alpaca's 200 calls/min Basic limit (default budget 180)."""

    def __init__(self, max_calls=180, period=60.0, clock=time.monotonic, sleep=time.sleep):
        self.max_calls, self.period = max_calls, period
        self._clock, self._sleep = clock, sleep
        self._calls = deque()

    def acquire(self):
        now = self._clock()
        while self._calls and now - self._calls[0] >= self.period:
            self._calls.popleft()
        if len(self._calls) >= self.max_calls:
            self._sleep(self.period - (now - self._calls[0]))
            return self.acquire()
        self._calls.append(self._clock())


class AlpacaBroker:
    """Paper by default. Live needs ALPACA_PAPER=false AND ALLOW_LIVE=true."""

    def __init__(self, settings, limiter=None, session_start=None, client=None):
        if not settings.paper and not settings.allow_live:
            raise RuntimeError("live trading blocked: set ALLOW_LIVE=true after the paper gate")
        if client is None:
            try:
                from alpaca.trading.client import TradingClient
            except Exception:
                raise BrokerError("broker client unavailable") from None
            try:
                client = TradingClient(
                    settings.alpaca_key, settings.alpaca_secret, paper=settings.paper
                )
            except Exception as exc:
                raise BrokerError(f"broker client failed: {_safe_detail(exc)}") from None
        self._client = client
        self._limiter = limiter or RateLimiter()
        # Optional callable that returns the account equity at the session open.
        self._session_start = session_start

    def session_open_equity(self):
        """Equity at the start of the trading session, or None when it is unknown.

        Alpaca's account object has no session-open equity field. `last_equity` is the
        previous *close*, so using it would hide an overnight gap (a 5% gap down would
        look like a 0% loss and the daily-loss guard would not trip). The bot therefore
        takes the value from an explicit provider and returns None when there is none;
        `RiskGate.approve` refuses every order on None, so the guard fails closed.
        """
        if self._session_start is None:
            return None
        try:
            raw = self._session_start()
            if isinstance(raw, bool):
                return None
            value = float(raw)
        except Exception:
            return None
        if not math.isfinite(value) or value <= 0:
            return None
        return value

    def account(self):
        try:
            self._limiter.acquire()
            a = self._client.get_account()
        except Exception as exc:
            raise BrokerError(f"broker account failed: {_safe_detail(exc)}") from None
        if a is None:
            raise BrokerError("broker account response missing required field: equity")
        try:
            raw_equity = a.get("equity") if isinstance(a, dict) else getattr(a, "equity", None)
        except Exception as exc:
            raise BrokerError(f"broker account response invalid: {_safe_detail(exc)}") from None
        if raw_equity is None or isinstance(raw_equity, bool):
            raise BrokerError("broker account response missing required field: equity")
        try:
            equity = float(raw_equity)
        except (TypeError, ValueError, OverflowError):
            raise BrokerError("broker account equity is not a number") from None
        if not math.isfinite(equity):
            raise BrokerError("broker account equity is not a finite number")
        if equity <= 0:
            raise BrokerError("broker account equity must be positive")
        positions = self.positions()
        return {"equity": equity, "start_equity": self.session_open_equity(),
                "open_positions": len(positions)}

    def positions(self):
        try:
            self._limiter.acquire()
            positions = self._client.get_all_positions()
        except Exception as exc:
            raise BrokerError(f"broker positions failed: {_safe_detail(exc)}") from None
        if not isinstance(positions, (list, tuple)):
            raise BrokerError("broker positions response is invalid")
        return positions

    def submit_bracket(self, symbol, qty, stop_price, take_profit, client_order_id=None):
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("invalid order: symbol is required")
        for name, value in (("qty", qty), ("stop_price", stop_price), ("take_profit", take_profit)):
            if not _positive_number(value):
                raise ValueError(f"invalid order: {name} must be positive and finite")
        try:
            from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
            from alpaca.trading.requests import (
                MarketOrderRequest, StopLossRequest, TakeProfitRequest,
            )
        except Exception:
            raise BrokerError("broker order types unavailable") from None
        try:
            self._limiter.acquire()
            req = MarketOrderRequest(
                symbol=symbol, qty=qty, side=OrderSide.BUY,
                time_in_force=TimeInForce.DAY, order_class=OrderClass.BRACKET,
                take_profit=TakeProfitRequest(limit_price=take_profit),
                stop_loss=StopLossRequest(stop_price=stop_price),
                client_order_id=client_order_id,
            )
        except Exception as exc:
            raise BrokerError(f"broker order request failed: {_safe_detail(exc)}") from None
        try:
            order = self._client.submit_order(req)
        except Exception as exc:
            raise BrokerError(f"broker order failed: {_safe_detail(exc)}") from None
        if order is None:
            raise BrokerError("broker order response missing id")
        try:
            if isinstance(order, dict):
                order_id, status = order.get("id"), order.get("status")
            else:
                order_id, status = getattr(order, "id", None), getattr(order, "status", None)
        except Exception as exc:
            raise BrokerError(f"broker order response invalid: {_safe_detail(exc)}") from None
        if order_id is None or (isinstance(order_id, str) and not order_id.strip()):
            raise BrokerError("broker order response missing id")
        status_text = str(status).lower() if status is not None else ""
        if any(word in status_text for word in ("reject", "cancel", "expired")):
            raise BrokerError("broker order rejected")
        return order
