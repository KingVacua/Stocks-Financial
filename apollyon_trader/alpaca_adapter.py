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

    def __init__(self, settings, limiter=None):
        if not settings.paper and not settings.allow_live:
            raise RuntimeError("live trading blocked: set ALLOW_LIVE=true after the paper gate")
        from alpaca.trading.client import TradingClient
        self._client = TradingClient(settings.alpaca_key, settings.alpaca_secret, paper=settings.paper)
        self._limiter = limiter or RateLimiter()

    def account(self):
        self._limiter.acquire()
        a = self._client.get_account()
        return {"equity": float(a.equity), "start_equity": float(a.last_equity),
                "open_positions": len(self.positions())}

    def positions(self):
        self._limiter.acquire()
        return self._client.get_all_positions()

    def submit_bracket(self, symbol, qty, stop_price, take_profit):
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest, StopLossRequest, TakeProfitRequest
        self._limiter.acquire()
        req = MarketOrderRequest(symbol=symbol, qty=qty, side=OrderSide.BUY,
                                 time_in_force=TimeInForce.DAY, order_class=OrderClass.BRACKET,
                                 take_profit=TakeProfitRequest(limit_price=take_profit),
                                 stop_loss=StopLossRequest(stop_price=stop_price))
        return self._client.submit_order(req)
