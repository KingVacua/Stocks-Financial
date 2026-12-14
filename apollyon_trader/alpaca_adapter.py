import time
from collections import deque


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

    def __init__(self, settings, limiter=None, session_start=None):
        if not settings.paper and not settings.allow_live:
            raise RuntimeError("live trading blocked: set ALLOW_LIVE=true after the paper gate")
        from alpaca.trading.client import TradingClient
        self._client = TradingClient(settings.alpaca_key, settings.alpaca_secret, paper=settings.paper)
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
            return float(self._session_start())
        except Exception:
            return None

    def account(self):
        self._limiter.acquire()
        a = self._client.get_account()
        return {"equity": float(a.equity), "start_equity": self.session_open_equity(),
                "open_positions": len(self.positions())}

    def positions(self):
        self._limiter.acquire()
        return self._client.get_all_positions()

    def submit_bracket(self, symbol, qty, stop_price, take_profit, client_order_id=None):
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest, StopLossRequest, TakeProfitRequest
        self._limiter.acquire()
        req = MarketOrderRequest(symbol=symbol, qty=qty, side=OrderSide.BUY,
                                 time_in_force=TimeInForce.DAY, order_class=OrderClass.BRACKET,
                                 take_profit=TakeProfitRequest(limit_price=take_profit),
                                 stop_loss=StopLossRequest(stop_price=stop_price),
                                 client_order_id=client_order_id)
        return self._client.submit_order(req)
