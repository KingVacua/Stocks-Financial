from decimal import Decimal, DecimalException
import math
import time
from collections import deque
from dataclasses import dataclass

from .money import floor_shares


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


def _is_number(value):
    """True for finite int/float, False for bool, None, str and NaN/inf."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def _limits_ok(lim):
    try:
        for value in (lim.risk_per_trade, lim.max_position_pct, lim.max_daily_loss_pct):
            if not _is_number(value) or value <= 0 or value > 1:
                return False
        if not _is_number(lim.max_order_notional) or lim.max_order_notional <= 0:
            return False
        for value in (
            lim.max_open_positions,
            lim.max_orders_per_min,
            lim.max_consecutive_errors,
            lim.max_consecutive_losses,
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                return False
        return True
    except (AttributeError, TypeError):
        return False


def _notional_within(qty, price, limit):
    """Compare the exact order value with the limit, allowing only float noise.

    Decimal(str(...)) compares the values a human wrote, rather than binary
    approximation artefacts such as 0.1 * 3 == 0.30000000000000004. The tiny
    tolerance is a few float ULPs of the limit; a real amount over the limit by
    even a fraction of a cent stays refused, never rounded through.
    """
    try:
        q = Decimal(str(qty))
        p = Decimal(str(price))
        cap = Decimal(str(limit))
        if not (q.is_finite() and p.is_finite() and cap.is_finite()):
            return False
        value = q * p
        if value <= cap:
            return True
        if isinstance(limit, float) and limit > 0:
            tolerance = Decimal(str(math.ulp(limit) * 4))
            if tolerance > 0 and value - cap <= tolerance:
                return True
        return False
    except (DecimalException, ArithmeticError, TypeError, ValueError):
        return False


def position_size(equity, entry, stop, risk_pct=0.01, max_position_pct=0.10):
    if not all(_is_number(v) for v in (equity, entry, stop, risk_pct, max_position_pct)):
        return 0
    if equity <= 0 or entry <= 0:
        return 0
    if risk_pct <= 0 or risk_pct > 1 or max_position_pct <= 0 or max_position_pct > 1:
        return 0
    try:
        eq = Decimal(str(equity))
        entry_d = Decimal(str(entry))
        per_share = abs(entry_d - Decimal(str(stop)))
        if not per_share.is_finite() or per_share <= 0:
            return 0
        risk_ratio = eq * Decimal(str(risk_pct)) / per_share
        cap_ratio = eq * Decimal(str(max_position_pct)) / entry_d
        # Preserve the old float overflow guard: absurd results return 0.
        limit = Decimal("1e308")
        if not risk_ratio.is_finite() or not cap_ratio.is_finite():
            return 0
        if risk_ratio > limit or cap_ratio > limit:
            return 0
        by_risk = floor_shares(risk_ratio)
        by_cap = floor_shares(cap_ratio)
    except (DecimalException, OverflowError, TypeError, ValueError, ZeroDivisionError):
        return 0
    if by_risk <= 0 or by_cap <= 0:
        return 0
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
            try:
                self._alert("critical", "kill_switch_tripped", {"reason": reason})
            except Exception:  # an alert problem must never block the trip
                pass

    def reset(self, reason=""):
        """Clear the switch only with an explicit operator reason. Returns True on success.

        The reason is required so a reset leaves a trace in the caller's log. A reset with
        no reason is refused, because clearing a safety stop is a deliberate act.
        """
        if not isinstance(reason, str) or not reason.strip():
            return False
        self.tripped, self.reason = False, ""
        return True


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
        limit = getattr(self.limits, "max_consecutive_errors", None)
        if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
            if self.errors >= limit:
                self.kill.trip("repeated errors")

    def record_ok(self):
        self.errors = 0

    def record_trade(self, pnl):
        if not _is_number(pnl):
            self.record_error()
            return
        self.losses = self.losses + 1 if pnl < 0 else 0
        limit = getattr(self.limits, "max_consecutive_losses", None)
        if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
            if self.losses >= limit:
                self.kill.trip("losing streak")

    def approve(self, order, account):
        """Check one order. Returns (allowed, reason). Never raises.

        order:   symbol, side ("buy"|"sell"), qty, price, stop (buy only),
                 position_qty (sell only: units currently held).
        account: equity, start_equity (session open), open_positions.

        Any missing or malformed input is refused. A missing session-open equity is
        refused too, because the daily-loss guard cannot run without it.
        """
        try:
            lim = self.limits
            if self.kill.tripped:
                return False, f"kill switch: {self.kill.reason}"
            if not isinstance(order, dict) or not isinstance(account, dict):
                return False, "order and account must be dicts"
            if not _limits_ok(lim):
                return False, "invalid risk limits"

            eq, start = account.get("equity"), account.get("start_equity")
            if not _is_number(eq):
                return False, "equity must be a finite number"
            if not _is_number(start) or start <= 0:
                self.kill.trip("session open equity unavailable")
                return False, "session open equity unavailable"

            if (start - eq) / start >= lim.max_daily_loss_pct:
                self.kill.trip("daily loss limit")
                return False, "daily loss limit"

            side, qty, price = order.get("side"), order.get("qty"), order.get("price")
            if side not in ("buy", "sell"):
                return False, "side must be buy or sell"
            if not _is_number(qty) or qty <= 0:
                return False, "qty must be a positive number"
            if not _is_number(price) or price <= 0:
                return False, "price must be a positive number"

            if side == "buy":
                stop = order.get("stop")
                if not _is_number(stop) or stop <= 0:
                    return False, "buy requires a positive stop"
                open_positions = account.get("open_positions", 0)
                if not _is_number(open_positions) or open_positions < 0:
                    return False, "open_positions must be a number"
                if open_positions >= lim.max_open_positions:
                    return False, "max open positions"
                allowed = position_size(eq, price, stop, lim.risk_per_trade, lim.max_position_pct)
                if qty > allowed:
                    return False, f"qty {qty} exceeds allowed {allowed}"
            else:
                held = order.get("position_qty")
                if not _is_number(held) or held < qty:
                    return False, "sell exceeds position"

            if not _notional_within(qty, price, lim.max_order_notional):
                return False, "max order notional"
            try:
                now = self._clock()
            except Exception:
                return False, "clock unavailable"
            if not _is_number(now):
                return False, "clock unavailable"
            while self._orders and now - self._orders[0] > 60:
                self._orders.popleft()
            if len(self._orders) >= lim.max_orders_per_min:
                return False, "order rate limit"
            self._orders.append(now)
            return True, "ok"
        except Exception:
            return False, "order check failed"
