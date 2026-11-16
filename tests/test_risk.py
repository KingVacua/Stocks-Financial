from apollyon_trader.alpaca_adapter import RateLimiter
from apollyon_trader.risk import KillSwitch, RiskGate, RiskLimits, position_size

ACCT = {"equity": 10000, "start_equity": 10000, "open_positions": 0}


def test_position_size_one_percent():
    assert position_size(10000, 50, 48, 0.01, 0.5) == 50


def test_position_size_cap():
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


def test_daily_loss_trips_kill_switch():
    g = RiskGate()
    ok, _ = g.approve({"symbol": "X", "side": "sell", "qty": 1, "price": 10},
                      {"equity": 9700, "start_equity": 10000, "open_positions": 0})
    assert not ok and g.kill.tripped


def test_repeated_errors_trip_and_alert():
    seen = []
    g = RiskGate(kill=KillSwitch(lambda *a: seen.append(a)))
    for _ in range(3):
        g.record_error()
    assert g.kill.tripped and seen[0][1] == "kill_switch_tripped"
    ok, _ = g.approve({"symbol": "X", "side": "sell", "qty": 1, "price": 10}, ACCT)
    assert not ok


def test_rate_limiter_waits():
    t = [0.0]
    sleeps = []
    rl = RateLimiter(2, 60.0, clock=lambda: t[0], sleep=lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)))
    for _ in range(3):
        rl.acquire()
    assert sleeps and sleeps[0] > 0
