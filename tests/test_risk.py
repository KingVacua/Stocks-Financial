from apollyon_trader.alpaca_adapter import RateLimiter
from apollyon_trader.risk import KillSwitch, RiskGate, RiskLimits, position_size

ACCT = {"equity": 10000, "start_equity": 10000, "open_positions": 0}
BUY = {"symbol": "X", "side": "buy", "qty": 10, "price": 50, "stop": 48}
SELL = {"symbol": "X", "side": "sell", "qty": 10, "price": 50, "position_qty": 10}


def test_position_size_caps_by_risk_and_exposure():
    assert position_size(10000, 50, 49.9, 0.01, 0.10) == 20


def test_buy_requires_stop():
    g = RiskGate()
    ok, why = g.approve({"symbol": "X", "side": "buy", "qty": 1, "price": 10}, ACCT)
    assert not ok and "stop" in why


def test_oversize_rejected():
    g = RiskGate(RiskLimits(max_order_notional=100000, max_position_pct=0.5))
    ok, _ = g.approve({"symbol": "X", "side": "buy", "qty": 51, "price": 50, "stop": 48}, ACCT)
    assert not ok


def test_valid_buy_approved():
    g = RiskGate(RiskLimits(max_order_notional=100000, max_position_pct=0.5))
    ok, _ = g.approve({"symbol": "X", "side": "buy", "qty": 50, "price": 50, "stop": 48}, ACCT)
    assert ok


def test_valid_sell_with_position_approved():
    g = RiskGate()
    ok, why = g.approve(SELL, ACCT)
    assert ok, why


def test_sell_without_position_rejected():
    g = RiskGate()
    order = {"symbol": "X", "side": "sell", "qty": 10, "price": 50}
    ok, why = g.approve(order, ACCT)
    assert not ok and "position" in why


def test_sell_larger_than_position_rejected():
    g = RiskGate()
    order = dict(SELL, qty=11)
    ok, why = g.approve(order, ACCT)
    assert not ok and "position" in why


def test_sell_negative_price_rejected():
    g = RiskGate()
    ok, why = g.approve(dict(SELL, price=-5), ACCT)
    assert not ok and "price" in why


def test_sell_without_position_cannot_use_negative_notional():
    # A negative notional used to slip under the max_order_notional cap.
    g = RiskGate()
    ok, _ = g.approve({"symbol": "X", "side": "sell", "qty": 10, "price": -5,
                       "position_qty": 100}, ACCT)
    assert not ok


def test_zero_and_negative_qty_rejected():
    g = RiskGate()
    assert not g.approve(dict(BUY, qty=0), ACCT)[0]
    assert not g.approve(dict(BUY, qty=-1), ACCT)[0]
    assert not g.approve(dict(SELL, qty=0), ACCT)[0]


def test_unknown_side_rejected():
    g = RiskGate()
    ok, why = g.approve({"symbol": "X", "side": "short", "qty": 1, "price": 10}, ACCT)
    assert not ok and "side" in why


def test_non_numeric_price_returns_reason():
    g = RiskGate()
    ok, why = g.approve(dict(BUY, price="10"), ACCT)
    assert not ok and "price" in why


def test_nan_price_returns_reason():
    g = RiskGate()
    ok, _ = g.approve(dict(BUY, price=float("nan")), ACCT)
    assert not ok


def test_non_finite_equity_returns_reason():
    g = RiskGate()
    ok, why = g.approve(BUY, {"equity": float("inf"), "start_equity": 10000, "open_positions": 0})
    assert not ok and "equity" in why


def test_daily_loss_trips_kill_switch():
    g = RiskGate()
    ok, _ = g.approve({"symbol": "X", "side": "sell", "qty": 1, "price": 10},
                      {"equity": 9700, "start_equity": 10000, "open_positions": 0})
    assert not ok and g.kill.tripped


def test_start_equity_zero_fails_closed():
    g = RiskGate()
    ok, why = g.approve(BUY, {"equity": 5000, "start_equity": 0, "open_positions": 0})
    assert not ok and "equity unavailable" in why
    assert g.kill.tripped


def test_start_equity_missing_fails_closed():
    g = RiskGate()
    ok, _ = g.approve(BUY, {"equity": 5000, "open_positions": 0})
    assert not ok and g.kill.tripped


def test_repeated_errors_trip_and_alert():
    seen = []
    g = RiskGate(kill=KillSwitch(lambda *a: seen.append(a)))
    for _ in range(3):
        g.record_error()
    assert g.kill.tripped and seen[0][1] == "kill_switch_tripped"
    ok, _ = g.approve({"symbol": "X", "side": "sell", "qty": 1, "price": 10}, ACCT)
    assert not ok


def test_kill_switch_alert_error_does_not_raise():
    def boom(*a):
        raise RuntimeError("webhook down")

    kill = KillSwitch(boom)
    kill.trip("test")  # must not raise
    assert kill.tripped


def test_kill_switch_reset_requires_reason():
    kill = KillSwitch()
    kill.trip("daily loss limit")
    assert kill.reset() is False
    assert kill.reset("   ") is False
    assert kill.tripped
    assert kill.reset("operator checked the fill") is True
    assert not kill.tripped


def test_rate_limiter_waits():
    t = [0.0]
    sleeps = []
    rl = RateLimiter(2, 60.0, clock=lambda: t[0], sleep=lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)))
    for _ in range(3):
        rl.acquire()
    assert sleeps and sleeps[0] > 0
