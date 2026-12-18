"""Adversarial hardening tests for config, risk, alerts, adapter and main."""

import logging
import math
import sys
import types
import uuid

import pytest

from apollyon_trader import alerts
from apollyon_trader import alpaca_adapter
from apollyon_trader import main as main_module
from apollyon_trader.alpaca_adapter import AlpacaBroker, BrokerError
from apollyon_trader.config import ConfigError, Settings
from apollyon_trader.risk import KillSwitch, RiskGate, RiskLimits, position_size

ACCT = {"equity": 10000, "start_equity": 10000, "open_positions": 0}
BUY = {"symbol": "X", "side": "buy", "qty": 10, "price": 50, "stop": 48}
SELL = {"symbol": "X", "side": "sell", "qty": 10, "price": 50, "position_qty": 10}

ENV_NAMES = (
    "ALPACA_API_KEY",
    "ALPACA_API_SECRET",
    "ALPACA_PAPER",
    "ALLOW_LIVE",
    "ALERT_WEBHOOK_URL",
    "RISK_PER_TRADE",
    "MAX_POSITION_PCT",
    "MAX_DAILY_LOSS_PCT",
)

BASE_ENV = {
    "ALPACA_API_KEY": "test-key",
    "ALPACA_API_SECRET": "test-secret",
    "ALPACA_PAPER": "true",
    "ALLOW_LIVE": "false",
    "ALERT_WEBHOOK_URL": "",
    "RISK_PER_TRADE": "0.01",
    "MAX_POSITION_PCT": "0.10",
    "MAX_DAILY_LOSS_PCT": "0.02",
}

UNSET = object()


@pytest.fixture(autouse=True)
def _clear_dedup():
    sent = getattr(alerts, "_SENT_EVENTS", None)
    if sent is not None:
        sent.clear()
    yield


def set_env(monkeypatch, **overrides):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    values = dict(BASE_ENV)
    values.update(overrides)
    for name, value in values.items():
        if value is UNSET:
            continue
        monkeypatch.setenv(name, value)


def no_network(*args, **kwargs):
    raise AssertionError("real network call attempted")


def test_missing_required_key_fails_plain(monkeypatch, capsys):
    set_env(monkeypatch, ALPACA_API_KEY=UNSET)
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    code = main_module.main()
    out = capsys.readouterr()
    text = out.out + out.err
    assert code != 0
    assert "ALPACA_API_KEY" in text
    assert "Traceback" not in text
    assert len(text.strip().splitlines()) == 1


@pytest.mark.parametrize(
    "overrides,setting",
    [
        ({"ALPACA_API_KEY": ""}, "ALPACA_API_KEY"),
        ({"ALPACA_API_KEY": "   "}, "ALPACA_API_KEY"),
        ({"ALPACA_API_SECRET": ""}, "ALPACA_API_SECRET"),
        ({"ALPACA_API_SECRET": "  "}, "ALPACA_API_SECRET"),
        ({"ALPACA_API_KEY": "YOUR_API_KEY_HERE"}, "ALPACA_API_KEY"),
        ({"ALPACA_API_SECRET": "changeme"}, "ALPACA_API_SECRET"),
        ({"ALPACA_API_KEY": "<api-key>"}, "ALPACA_API_KEY"),
        ({"RISK_PER_TRADE": "abc"}, "RISK_PER_TRADE"),
        ({"RISK_PER_TRADE": "nan"}, "RISK_PER_TRADE"),
        ({"RISK_PER_TRADE": "-0.01"}, "RISK_PER_TRADE"),
        ({"RISK_PER_TRADE": "0"}, "RISK_PER_TRADE"),
        ({"MAX_POSITION_PCT": "0"}, "MAX_POSITION_PCT"),
        ({"MAX_POSITION_PCT": "-0.1"}, "MAX_POSITION_PCT"),
        ({"MAX_POSITION_PCT": "1.01"}, "MAX_POSITION_PCT"),
        ({"MAX_DAILY_LOSS_PCT": "-0.02"}, "MAX_DAILY_LOSS_PCT"),
        ({"MAX_DAILY_LOSS_PCT": "101"}, "MAX_DAILY_LOSS_PCT"),
        ({"ALPACA_PAPER": "maybe"}, "ALPACA_PAPER"),
        ({"ALLOW_LIVE": "yes"}, "ALLOW_LIVE"),
    ],
)
def test_bad_config_fails_plain_no_network(monkeypatch, capsys, overrides, setting):
    set_env(monkeypatch, **overrides)
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    code = main_module.main()
    out = capsys.readouterr()
    text = out.out + out.err
    assert code != 0
    assert setting in text
    assert "Traceback" not in text
    assert "test-key" not in text
    assert "test-secret" not in text
    assert len(text.strip().splitlines()) == 1


def test_settings_from_env_rejects_bad_value_without_secret(monkeypatch):
    set_env(monkeypatch, RISK_PER_TRADE="-1", ALERT_WEBHOOK_URL="https://hooks.example.test/not-a-real-path")
    with pytest.raises(ConfigError) as excinfo:
        Settings.from_env()
    message = str(excinfo.value)
    assert "RISK_PER_TRADE" in message
    assert "hooks.example.test" not in message
    assert "test-key" not in message


def test_dry_run_without_keys_places_no_order_or_file(monkeypatch, tmp_path, capsys):
    set_env(monkeypatch, ALPACA_API_KEY=UNSET, ALPACA_API_SECRET=UNSET)
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    monkeypatch.chdir(tmp_path)

    def broker_must_not_be_built(*args, **kwargs):
        raise AssertionError("broker must not be built in dry run")

    monkeypatch.setattr(alpaca_adapter, "AlpacaBroker", broker_must_not_be_built)
    assert main_module.main() == 0
    assert list(tmp_path.iterdir()) == []
    out = capsys.readouterr()
    assert "Traceback" not in out.out + out.err


def test_live_blocked_is_plain_nonzero_no_network(monkeypatch, capsys, tmp_path):
    secret_url = "https://hooks.example.test/secret-token"
    set_env(
        monkeypatch,
        ALPACA_PAPER="false",
        ALLOW_LIVE="false",
        ALERT_WEBHOOK_URL=secret_url,
    )
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    monkeypatch.chdir(tmp_path)
    code = main_module.main()
    out = capsys.readouterr()
    text = out.out + out.err
    assert code != 0
    assert "Traceback" not in text
    assert "ALLOW_LIVE" in text or "live trading" in text.lower()
    assert "secret-token" not in text
    assert "hooks.example.test" not in text
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "equity,entry,stop,risk_pct,max_position_pct",
    [
        (0, 50, 49, 0.01, 0.1),
        (-100, 50, 49, 0.01, 0.1),
        (10000, 0, 49, 0.01, 0.1),
        (10000, 50, 50, 0.01, 0.1),
        (10000, 50, float("nan"), 0.01, 0.1),
        (10000, 50, float("inf"), 0.01, 0.1),
        (float("nan"), 50, 49, 0.01, 0.1),
        ("10000", 50, 49, 0.01, 0.1),
        (10000, 50, 49, float("nan"), 0.1),
        (10000, 50, 49, -0.01, 0.1),
        (10000, 50, 49, "0.01", 0.1),
        (10000, 50, 49, 0.01, 2.0),
        (10000, 50, 49, 0.01, "0.1"),
        (1e308, 5e-324, 0.0, 1.0, 1.0),
    ],
)
def test_position_size_bad_inputs_are_safe(
    equity, entry, stop, risk_pct, max_position_pct
):
    result = position_size(equity, entry, stop, risk_pct, max_position_pct)
    assert isinstance(result, int)
    assert result >= 0
    assert not math.isnan(result)


def test_position_size_never_crashes_on_overflow():
    result = position_size(1e308, 1e-300, 0.0, 1.0, 1.0)
    assert isinstance(result, int)
    assert result >= 0


@pytest.mark.parametrize(
    "stop",
    [0, -1, float("nan"), float("inf"), "10", None, True],
)
def test_bad_stop_is_refused(stop):
    g = RiskGate()
    ok, _ = g.approve(dict(BUY, stop=stop), ACCT)
    assert not ok


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), "10", None, True])
def test_bad_price_and_qty_are_refused(value):
    g = RiskGate()
    assert not g.approve(dict(BUY, price=value), ACCT)[0]
    assert not g.approve(dict(BUY, qty=value), ACCT)[0]
    assert not g.approve(dict(SELL, price=value), ACCT)[0]
    assert not g.approve(dict(SELL, qty=value), ACCT)[0]


def test_exact_limit_passes_and_one_cent_over_is_refused():
    acct = {"equity": 100000, "start_equity": 100000, "open_positions": 0}
    limits = RiskLimits(
        max_order_notional=1000.0,
        max_position_pct=1.0,
        risk_per_trade=1.0,
    )
    exact = {"symbol": "X", "side": "buy", "qty": 100, "price": 10.0, "stop": 9.0}
    g = RiskGate(limits)
    ok, why = g.approve(exact, acct)
    assert ok, why
    over = dict(exact, price=10.01)
    ok, why = RiskGate(limits).approve(over, acct)
    assert not ok and "notional" in why


def test_float_rounding_at_limit_and_over_limit():
    acct = {"equity": 100, "start_equity": 100, "open_positions": 0}
    limits = RiskLimits(
        max_order_notional=0.3,
        max_position_pct=1.0,
        risk_per_trade=1.0,
    )
    # 0.1 * 3 is 0.30000000000000004 in float; mathematically it is at the limit.
    at_limit = {"symbol": "X", "side": "buy", "qty": 0.1, "price": 3, "stop": 2.9}
    ok, why = RiskGate(limits).approve(at_limit, acct)
    assert ok, why
    # 0.1 + 0.2 float noise must not reject an order that is exactly at the limit.
    noisy = {"symbol": "X", "side": "buy", "qty": 0.1 + 0.2, "price": 1, "stop": 0.9}
    ok, why = RiskGate(limits).approve(noisy, acct)
    assert ok, why
    # A real amount over the limit must not be rounded down under the limit.
    sub_cent_over = {
        "symbol": "X",
        "side": "buy",
        "qty": 1,
        "price": 1000.004,
        "stop": 999.0,
    }
    limits_1000 = RiskLimits(
        max_order_notional=1000.0,
        max_position_pct=1.0,
        risk_per_trade=1.0,
    )
    acct_1000 = {"equity": 100000, "start_equity": 100000, "open_positions": 0}
    ok, why = RiskGate(limits_1000).approve(sub_cent_over, acct_1000)
    assert not ok and "notional" in why
    tiny_over = {"symbol": "X", "side": "buy", "qty": 1, "price": 0.3000000001, "stop": 0.2}
    ok, why = RiskGate(limits).approve(tiny_over, acct)
    assert not ok and "notional" in why


@pytest.mark.parametrize(
    "limits",
    [
        RiskLimits(max_order_notional=float("nan")),
        RiskLimits(max_order_notional=float("inf")),
        RiskLimits(max_order_notional=-10),
        RiskLimits(max_order_notional=0),
        RiskLimits(max_daily_loss_pct=float("nan")),
        RiskLimits(max_daily_loss_pct=-0.02),
        RiskLimits(max_daily_loss_pct=1.01),
        RiskLimits(max_position_pct="0.1"),
        RiskLimits(risk_per_trade=float("nan")),
    ],
)
def test_bad_risk_limits_refuse_without_crash(limits):
    g = RiskGate(limits)
    ok, _ = g.approve(SELL, ACCT)
    assert not ok


def test_extreme_prices_and_amounts_refused_without_crash():
    acct = {"equity": 1e308, "start_equity": 1e308, "open_positions": 0}
    orders = [
        {"symbol": "X", "side": "buy", "qty": 1e308, "price": 1e308, "stop": 1},
        {"symbol": "X", "side": "buy", "qty": 1, "price": 1e308, "stop": 1e-308},
        {"symbol": "X", "side": "sell", "qty": 1e308, "price": 1e308, "position_qty": 1e308},
    ]
    for order in orders:
        ok, _ = RiskGate().approve(order, acct)
        assert not ok


def test_record_trade_bad_pnl_does_not_crash():
    g = RiskGate()
    for value in (None, "loss", float("nan"), float("inf")):
        g.record_trade(value)
    ok, _ = g.approve(SELL, ACCT)
    assert isinstance(ok, bool)


def test_kill_switch_bad_limits_do_not_crash():
    g = RiskGate(RiskLimits(max_consecutive_errors=None, max_consecutive_losses="x"))
    for _ in range(3):
        g.record_error()
    g.record_trade(-1)
    assert g.kill.tripped or g.errors >= 1


class _Response:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _unique_event(name="evt"):
    return f"{name}-{uuid.uuid4().hex}"


def _unique_url():
    return f"https://hooks.example.test/{uuid.uuid4().hex}"


def test_alert_missing_webhook_plain_line_no_network(monkeypatch, caplog):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "")
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    with caplog.at_level(logging.DEBUG, logger="alerts"):
        assert alerts.send_alert("info", _unique_event(), url="") is False
    assert caplog.records
    assert "webhook" in caplog.text.lower()
    assert "http://" not in caplog.text
    assert "https://" not in caplog.text


@pytest.mark.parametrize(
    "failure",
    [
        OSError("network down at https://api.alpaca.markets/v2/orders?key=not-a-real-value"),
        TimeoutError("timed out talking to https://hooks.example.test/not-a-real-path"),
        ValueError("Expecting value: non-JSON body https://api.alpaca.markets?key=not-a-real-value"),
    ],
)
def test_alert_send_failures_one_plain_line_no_secret(
    monkeypatch, caplog, failure
):
    def boom(*args, **kwargs):
        raise failure

    monkeypatch.setattr(alerts.urllib.request, "urlopen", boom)
    with caplog.at_level(logging.DEBUG, logger="alerts"):
        assert alerts.send_alert("critical", _unique_event(), url=_unique_url()) is False
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "\n" not in message
    assert "https://" not in message
    assert "not-a-real-value" not in message
    assert "not-a-real-path" not in message


def test_alert_non_200_response_plain_line(monkeypatch, caplog):
    monkeypatch.setattr(
        alerts.urllib.request, "urlopen", lambda *a, **k: _Response(500)
    )
    with caplog.at_level(logging.DEBUG, logger="alerts"):
        assert alerts.send_alert("info", _unique_event(), url=_unique_url()) is False
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "500" in message
    assert "https://" not in message


def test_alert_refusal_does_not_print_webhook_url(monkeypatch, caplog):
    url = "http://remote.example.test/hook?token=not-a-real-token"
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    with caplog.at_level(logging.DEBUG, logger="alerts"):
        assert alerts.send_alert("info", _unique_event(), url=url) is False
    assert "not-a-real-token" not in caplog.text
    assert "remote.example.test" not in caplog.text
    assert len(caplog.records) == 1


def test_alert_not_sent_twice_for_same_event(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        return _Response(200)

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_urlopen)
    url = _unique_url()
    event = _unique_event("dup")
    assert alerts.send_alert("info", event, url=url) is True
    assert alerts.send_alert("info", event, url=url) is False
    assert len(calls) == 1


def test_alert_not_sent_twice_after_failure(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        raise OSError("down")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_urlopen)
    url = _unique_url()
    event = _unique_event("faildup")
    assert alerts.send_alert("critical", event, url=url) is False
    assert alerts.send_alert("critical", event, url=url) is False
    assert len(calls) == 1


def test_kill_switch_alerts_once_on_repeated_trip(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        return _Response(200)

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_urlopen)
    url = _unique_url()
    kill = KillSwitch(
        lambda level, event, detail: alerts.send_alert(level, event, detail, url=url)
    )
    kill.trip("daily loss limit")
    kill.trip("daily loss limit")
    assert len(calls) == 1


class FakeClient:
    def __init__(self, account=None, positions=None, account_error=None,
                 positions_error=None, order=None, order_error=None):
        self.account_response = account
        self.positions_response = [] if positions is None else positions
        self.account_error = account_error
        self.positions_error = positions_error
        self.order_response = order
        self.order_error = order_error
        self.orders = []

    def get_account(self):
        if self.account_error is not None:
            raise self.account_error
        return self.account_response

    def get_all_positions(self):
        if self.positions_error is not None:
            raise self.positions_error
        return self.positions_response

    def submit_order(self, req):
        if self.order_error is not None:
            raise self.order_error
        self.orders.append(req)
        return self.order_response


class Simple:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def broker_settings(**kwargs):
    values = {
        "paper": True,
        "allow_live": False,
        "alpaca_key": "test-key",
        "alpaca_secret": "test-secret",
        "webhook_url": "",
        "risk_per_trade": 0.01,
        "max_position_pct": 0.10,
        "max_daily_loss_pct": 0.02,
    }
    values.update(kwargs)
    return Simple(**values)


def test_live_blocked_without_allow_live():
    with pytest.raises(RuntimeError):
        AlpacaBroker(broker_settings(paper=False, allow_live=False), client=FakeClient())


def test_account_missing_field_refused():
    client = FakeClient(account=Simple())
    broker = AlpacaBroker(broker_settings(), client=client)
    with pytest.raises(BrokerError) as excinfo:
        broker.account()
    assert "equity" in str(excinfo.value)


@pytest.mark.parametrize(
    "failure",
    [
        ValueError("Expecting value: invalid JSON https://api.alpaca.markets/v2/account?key=not-a-real-value"),
        TimeoutError("timed out https://api.alpaca.markets/v2/account"),
        ConnectionResetError("connection reset at https://api.alpaca.markets"),
        OSError("HTTP 500 at https://api.alpaca.markets?key=not-a-real-value"),
    ],
)
def test_account_broker_failures_safe(failure):
    client = FakeClient(account=Simple(equity="10000"), account_error=failure)
    broker = AlpacaBroker(broker_settings(), client=client)
    with pytest.raises(BrokerError) as excinfo:
        broker.account()
    message = str(excinfo.value)
    assert "not-a-real-value" not in message
    assert "https://" not in message
    assert "api.alpaca" not in message


@pytest.mark.parametrize("positions", [None, "bad", 5])
def test_bad_positions_shape_refused(positions):
    client = FakeClient(account=Simple(equity="10000"), positions=positions)
    # None becomes [] in the helper; force a bad shape explicitly.
    client.positions_response = positions
    broker = AlpacaBroker(broker_settings(), client=client)
    with pytest.raises(BrokerError):
        broker.account()


def _install_fake_alpaca(monkeypatch):
    alpaca = types.ModuleType("alpaca")
    trading = types.ModuleType("alpaca.trading")
    enums = types.ModuleType("alpaca.trading.enums")
    requests = types.ModuleType("alpaca.trading.requests")
    enums.OrderClass = Simple(BRACKET="bracket")
    enums.OrderSide = Simple(BUY="buy")
    enums.TimeInForce = Simple(DAY="day")
    requests.MarketOrderRequest = lambda **kwargs: Simple(**kwargs)
    requests.StopLossRequest = lambda **kwargs: Simple(**kwargs)
    requests.TakeProfitRequest = lambda **kwargs: Simple(**kwargs)
    trading.enums = enums
    trading.requests = requests
    alpaca.trading = trading
    for name, module in {
        "alpaca": alpaca,
        "alpaca.trading": trading,
        "alpaca.trading.enums": enums,
        "alpaca.trading.requests": requests,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)


def test_submit_bracket_rejected_leaves_no_state(monkeypatch, tmp_path):
    _install_fake_alpaca(monkeypatch)
    monkeypatch.chdir(tmp_path)
    client = FakeClient(
        order_error=RuntimeError("order rejected by broker at https://api.alpaca.markets?key=not-a-real-value")
    )
    broker = AlpacaBroker(broker_settings(), client=client)
    with pytest.raises(BrokerError) as excinfo:
        broker.submit_bracket("X", 10, 48, 55)
    message = str(excinfo.value)
    assert "not-a-real-value" not in message
    assert "https://" not in message
    assert client.orders == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "response",
    [None, Simple(), Simple(id="", status="rejected"), Simple(status="rejected")],
)
def test_submit_bracket_bad_response_refused(monkeypatch, response):
    _install_fake_alpaca(monkeypatch)
    client = FakeClient(order=response)
    broker = AlpacaBroker(broker_settings(), client=client)
    with pytest.raises(BrokerError):
        broker.submit_bracket("X", 10, 48, 55)


def test_submit_bracket_success_returns_order(monkeypatch):
    _install_fake_alpaca(monkeypatch)
    order = Simple(id="order-1", status="accepted")
    client = FakeClient(order=order)
    broker = AlpacaBroker(broker_settings(), client=client)
    assert broker.submit_bracket("X", 10, 48, 55) is order
    assert len(client.orders) == 1


def test_main_broker_failure_plain_nonzero_no_secret(monkeypatch, capsys, tmp_path):
    set_env(monkeypatch)
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    monkeypatch.chdir(tmp_path)

    class FailingBroker:
        def __init__(self, settings, *args, **kwargs):
            pass

        def account(self):
            raise BrokerError(
                "broker account failed: https://api.alpaca.markets?key=test-key"
            )

    monkeypatch.setattr(alpaca_adapter, "AlpacaBroker", FailingBroker)
    code = main_module.main()
    out = capsys.readouterr()
    text = out.out + out.err
    assert code != 0
    assert "Traceback" not in text
    assert "test-key" not in text
    assert "api.alpaca" not in text
    assert len(text.strip().splitlines()) == 1
    assert list(tmp_path.iterdir()) == []


def test_main_broker_success_never_places_order(monkeypatch, capsys, tmp_path):
    set_env(monkeypatch)
    monkeypatch.setattr(alerts.urllib.request, "urlopen", no_network)
    monkeypatch.chdir(tmp_path)
    submitted = []

    class GoodBroker:
        def __init__(self, settings, *args, **kwargs):
            self.settings = settings

        def account(self):
            return {"equity": 10000.0, "start_equity": 10000.0, "open_positions": 0}

        def submit_bracket(self, *args, **kwargs):
            submitted.append(args)
            raise AssertionError("main must not place orders")

    monkeypatch.setattr(alpaca_adapter, "AlpacaBroker", GoodBroker)
    assert main_module.main() == 0
    assert submitted == []
    assert list(tmp_path.iterdir()) == []


def test_main_alert_failure_does_not_crash_or_print_url(monkeypatch, caplog, capsys):
    set_env(
        monkeypatch,
        ALPACA_API_KEY=UNSET,
        ALPACA_API_SECRET=UNSET,
        ALERT_WEBHOOK_URL="https://hooks.example.test/not-a-real-token",
    )

    def boom(*args, **kwargs):
        raise TimeoutError("timed out https://hooks.example.test/not-a-real-token")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", boom)
    with caplog.at_level(logging.DEBUG, logger="alerts"):
        code = main_module.main()
    out = capsys.readouterr()
    text = out.out + out.err + caplog.text
    assert code == 0
    assert "Traceback" not in text
    assert "not-a-real-token" not in text
    assert "hooks.example.test" not in text
    assert len([r for r in caplog.records if r.name == "alerts"]) == 1
