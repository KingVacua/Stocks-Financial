import math
import time
from collections import deque
from dataclasses import dataclass


@dataclass
class RiskLimits:
    risk_per_trade: float = 0.01
    max_position_pct: float = 0.10
    max_order_notional: float = 1000.0
    max_daily_loss_pct: float = 0.02
    max_open_positions: int = 5
    max_orders_per_min: int = 10
    max_consecutive_errors: int = 3
    max_consecutive_losses: int = 5


def position_size(equity, entry, stop, risk_pct=0.01, max_position_pct=0.10):
    per_share = abs(entry - stop)
    if equity <= 0 or entry <= 0 or per_share <= 0:
        return 0
    by_risk = math.floor(equity * risk_pct / per_share)
    by_cap = math.floor(equity * max_position_pct / entry)
    return max(0, min(by_risk, by_cap))


class KillSwitch:
    def __init__(self, alert=None):
        self.tripped = False
        self.reason = ""
        self._alert = alert

    def trip(self, reason):
        if self.tripped:
            return
        self.tripped, self.reason = True, reason
        if self._alert:
            self._alert("critical", "kill_switch_tripped", {"reason": reason})

    def reset(self):
        self.tripped, self.reason = False, ""


class RiskGate:
    def __init__(self, limits=None, kill=None, clock=time.monotonic):
        self.limits = limits or RiskLimits()
        self.kill = kill or KillSwitch()
        self._clock = clock
        self._orders = deque()
        self.errors = 0
        self.losses = 0

    def record_error(self):
        self.errors += 1
        if self.errors >= self.limits.max_consecutive_errors:
            self.kill.trip("repeated errors")

    def record_ok(self):
        self.errors = 0

    def record_trade(self, pnl):
        self.losses = self.losses + 1 if pnl < 0 else 0
        if self.losses >= self.limits.max_consecutive_losses:
            self.kill.trip("losing streak")

    def approve(self, order, account):
        """order: symbol, side, qty, price, stop. account: equity, start_equity, open_positions."""
        lim = self.limits
        if self.kill.tripped:
            return False, f"kill switch: {self.kill.reason}"
        eq, start = account["equity"], account["start_equity"]
        if start > 0 and (start - eq) / start >= lim.max_daily_loss_pct:
            self.kill.trip("daily loss limit")
            return False, "daily loss limit"
        if order["qty"] <= 0:
            return False, "qty must be positive"
        if order["side"] == "buy":
            if not order.get("stop"):
                return False, "buy requires a stop"
            if account["open_positions"] >= lim.max_open_positions:
                return False, "max open positions"
            allowed = position_size(eq, order["price"], order["stop"],
                                    lim.risk_per_trade, lim.max_position_pct)
            if order["qty"] > allowed:
                return False, f"qty {order['qty']} exceeds allowed {allowed}"
        if order["qty"] * order["price"] > lim.max_order_notional:
            return False, "max order notional"
        now = self._clock()
        while self._orders and now - self._orders[0] > 60:
            self._orders.popleft()
        if len(self._orders) >= lim.max_orders_per_min:
            return False, "order rate limit"
        self._orders.append(now)
        return True, "ok"
