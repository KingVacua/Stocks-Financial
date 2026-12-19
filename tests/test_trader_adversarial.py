"""Second-round adversarial tests for trader maths, files, guards and reports."""

import csv
import errno
import io
import json
import os
import stat
import threading
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pytest

from apollyon_trader import ledger
from apollyon_trader.alpaca_adapter import AlpacaBroker
from apollyon_trader.config import ConfigError, Settings
from apollyon_trader.ledger import LedgerError
from apollyon_trader.money import ROUNDING, ROUND_HALF_UP, format_money, round_money
from apollyon_trader.risk import RiskGate, RiskLimits, position_size

ROOT = Path(__file__).resolve().parent.parent
FIELDS = list(ledger.REQUIRED_FIELDS)
NOW = datetime(2026, 12, 19, 20, 0, 0, tzinfo=timezone.utc)
TOKEN = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
ACCOUNT = "ACCT-987654321"
HOSTILE = 'quote" single\' $(touch pwned) `echo hi`\n' + "@mention [link](https://example.invalid)"


def row(**overrides):
    base = {
        "timestamp": "2026-12-19T10:00:00+00:00",
        "symbol": "AAPL",
        "side": "buy",
        "qty": 1,
        "price": 10,
        "fee": 0,
        "deposit": 0,
        "note": "",
    }
    base.update(overrides)
    return base


def write_json(tmp_path, rows, name="trades.json"):
    path = tmp_path / name
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def write_csv(tmp_path, rows, header=None, name="trades.csv"):
    path = tmp_path / name
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header or FIELDS, extrasaction="ignore")
        writer.writeheader()
        for item in rows:
            writer.writerow(item)
    return path


def run_cli(capsys, *args):
    code = ledger.main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def assert_plain_error(code, out, err, needle, *, tmp_path=None):
    assert code != 0
    assert out == ""
    text = err.strip()
    assert "Traceback" not in err
    lines = text.splitlines()
    assert len(lines) == 1, err
    assert lines[0].startswith("Error: "), err
    assert needle in lines[0]
    if tmp_path is not None:
        assert str(tmp_path) not in err


# 1. Numbers


@pytest.mark.parametrize(
    "overrides,needle",
    [
        ({"price": 0}, "price"),
        ({"price": -0.01}, "price"),
        ({"qty": -1}, "qty"),
        ({"qty": 0}, "qty"),
        ({"price": 1e300}, "too large"),
        ({"qty": 1e300}, "too large"),
        ({"fee": -1}, "fee"),
        ({"deposit": -1}, "deposit"),
    ],
)
def test_bad_numbers_refused_before_write(tmp_path, overrides, needle):
    source = write_json(tmp_path, [row(**overrides)])
    out = tmp_path / "report.json"
    old = b'{"old": true}\n'
    out.write_bytes(old)
    with pytest.raises(LedgerError) as excinfo:
        ledger.process_file(source, out, now=NOW)
    assert needle in str(excinfo.value)
    assert out.read_bytes() == old
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([source.name, out.name])


def test_fractional_share_is_kept_not_silently_rounded(tmp_path):
    source = write_json(tmp_path, [row(qty=0.5, price=10, fee=0.01)])
    report = ledger.process_file(source, now=NOW)
    assert report["rows"][0]["qty"] == "0.5"
    assert report["rows"][0]["gross"] == "5.00"
    assert report["rows"][0]["net"] == "4.99"
    assert report["positions"]["AAPL"] == "0.5"


def test_rounding_rule_is_one_half_up_cents_rule(tmp_path):
    assert ROUNDING == ROUND_HALF_UP
    assert round_money("0.005") == Decimal("0.01")
    assert round_money("2.675") == Decimal("2.68")
    assert format_money("0.005") == "0.01"
    rows = [
        row(qty=1, price=10.005, fee=0.005, deposit=0.005),
        row(qty=1, price=10.005, fee=0.005, deposit=0.005),
    ]
    report = ledger.process_file(write_json(tmp_path, rows), now=NOW)
    for item in report["rows"]:
        assert item["price"] == "10.01"
        assert item["gross"] == "10.01"
        assert item["fee"] == "0.01"
        assert item["deposit"] == "0.01"
    assert report["totals"]["gross"] == "20.02"
    assert report["totals"]["fees"] == "0.02"
    assert report["totals"]["deposits"] == "0.02"
    assert report["totals"]["net"] == "20.00"
    assert report["totals"]["gross"] == format_money(
        sum(Decimal(r["gross"]) for r in report["rows"])
    )


def test_exact_decimal_position_size_avoids_float_floor_loss():
    # Old float math gave 99 because 100 * 0.01 / (1 - 0.99) was 99.999....
    assert position_size(100, 1, 0.99, 0.01, 1.0) == 100


def test_existing_float_money_shape_is_unchanged_and_reported(tmp_path):
    limits = RiskLimits()
    assert isinstance(limits.max_order_notional, float)
    acct = {"equity": 100, "start_equity": 100, "open_positions": 0}
    gate = RiskGate(RiskLimits(max_order_notional=0.3, max_position_pct=1.0, risk_per_trade=1.0))
    noisy = {"symbol": "X", "side": "buy", "qty": 0.1 + 0.2, "price": 1, "stop": 0.9}
    ok, why = gate.approve(noisy, acct)
    assert ok, why
    report = ledger.process_file(
        write_json(tmp_path, [row(qty=0.3, price=1, fee=0.1 + 0.2)]),
        now=NOW,
    )
    assert report["rows"][0]["qty"] == "0.3"
    assert report["rows"][0]["fee"] == "0.30"
    with pytest.raises(LedgerError) as excinfo:
        ledger.process_file(
            write_json(tmp_path, [row(qty=0.1 + 0.2, price=1)], name="noisy.json"),
            now=NOW,
        )
    assert "decimal places" in str(excinfo.value)


# 2. Input


def test_missing_empty_and_wrong_extension_files_refused_plainly(tmp_path, capsys):
    missing = tmp_path / "missing.json"
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    text = tmp_path / "trades.txt"
    text.write_text("timestamp=2026", encoding="utf-8")
    out = tmp_path / "report.json"
    for path, needle in (
        (missing, "does not exist"),
        (empty, "empty"),
        (text, "json or .csv"),
    ):
        code, stdout, stderr = run_cli(capsys, str(path), "--output", str(out))
        assert_plain_error(code, stdout, stderr, needle, tmp_path=tmp_path)
        assert not out.exists()


def test_not_json_or_not_csv_refused_plainly(tmp_path, capsys):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("not,a,valid,header\n1,2\n", encoding="utf-8")
    out = tmp_path / "report.json"
    for path, needle in (
        (bad_json, "valid JSON"),
        (bad_csv, "missing column"),
    ):
        code, stdout, stderr = run_cli(capsys, str(path), "--output", str(out))
        assert_plain_error(code, stdout, stderr, needle, tmp_path=tmp_path)
        assert not out.exists()


@pytest.mark.parametrize(
    "overrides,needle",
    [
        ({"qty": ["10"]}, "qty"),
        ({"price": ["10"]}, "price"),
        ({"fee": {"x": 1}}, "fee"),
        ({"deposit": True}, "deposit"),
        ({"timestamp": 20261219}, "timestamp"),
        ({"symbol": {"x": 1}}, "symbol"),
        ({"note": ["x"]}, "note"),
        ({"side": "short"}, "side"),
    ],
)
def test_wrong_types_refused_plainly(tmp_path, capsys, overrides, needle):
    source = write_json(tmp_path, [row(**overrides)])
    out = tmp_path / "report.json"
    out.write_text('{"old": true}\n', encoding="utf-8")
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, needle, tmp_path=tmp_path)
    assert out.read_text() == '{"old": true}\n'


def test_missing_and_extra_columns_refused_json_and_csv(tmp_path, capsys):
    out = tmp_path / "report.json"
    missing_row = row()
    del missing_row["price"]
    missing_json = write_json(tmp_path, [missing_row], name="missing.json")
    extra_json = write_json(tmp_path, [dict(row(), surprise=1)], name="extra.json")
    missing_csv = write_csv(
        tmp_path, [row()], header=[f for f in FIELDS if f != "price"], name="missing.csv"
    )
    extra_csv = write_csv(
        tmp_path, [row()], header=FIELDS + ["surprise"], name="extra.csv"
    )
    for path, needle in (
        (missing_json, "missing column"),
        (extra_json, "extra column"),
        (missing_csv, "missing column"),
        (extra_csv, "extra column"),
    ):
        code, stdout, stderr = run_cli(capsys, str(path), "--output", str(out))
        assert_plain_error(code, stdout, stderr, needle, tmp_path=tmp_path)
        assert not out.exists()


def test_csv_blank_row_refused_plainly(tmp_path, capsys):
    source = write_csv(tmp_path, [row()], name="blank.csv")
    with source.open("a", encoding="utf-8") as handle:
        handle.write("\n")
    out = tmp_path / "report.json"
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, "blank row", tmp_path=tmp_path)
    assert not out.exists()


@pytest.mark.parametrize(
    "value",
    ["not-a-date", "2026-13-01T00:00:00+00:00", "2026-02-30T00:00:00+00:00", ""],
)
def test_bad_dates_refused_plainly(tmp_path, capsys, value):
    source = write_json(tmp_path, [row(timestamp=value)])
    out = tmp_path / "report.json"
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, "timestamp", tmp_path=tmp_path)
    assert not out.exists()


def test_csv_valid_input_works(tmp_path):
    source = write_csv(tmp_path, [row(qty="0.5", price="10.00", fee="0.25", note="ok")])
    report = ledger.process_file(source, now=NOW)
    assert report["status"] == "OK"
    assert report["positions"]["AAPL"] == "0.5"
    assert report["totals"]["gross"] == "5.00"
    assert report["totals"]["fees"] == "0.25"
    assert report["totals"]["net"] == "4.75"


# 3. Time


def test_rows_out_of_order_give_same_report_bytes(tmp_path):
    first = row(timestamp="2026-12-19T09:00:00+00:00", side="buy", qty=1)
    second = row(timestamp="2026-12-19T10:00:00+00:00", side="sell", qty=1)
    a = ledger.process_file(write_json(tmp_path, [second, first], name="a.json"), now=NOW)
    b = ledger.process_file(write_json(tmp_path, [first, second], name="b.json"), now=NOW)
    assert ledger.report_text(a) == ledger.report_text(b)
    assert [r["side"] for r in a["rows"]] == ["buy", "sell"]


def test_same_time_rows_are_deterministic_and_offsets_compare_as_utc(tmp_path):
    rows = [
        row(timestamp="2026-12-19T10:00:00-05:00", symbol="MSFT", qty=2),
        row(timestamp="2026-12-19T15:00:00Z", symbol="AAPL", qty=1),
    ]
    a = ledger.process_file(write_json(tmp_path, rows, name="a.json"), now=NOW)
    b = ledger.process_file(write_json(tmp_path, list(reversed(rows)), name="b.json"), now=NOW)
    assert ledger.report_text(a) == ledger.report_text(b)
    assert [r["symbol"] for r in a["rows"]] == ["AAPL", "MSFT"]
    assert a["rows"][0]["timestamp"] == "2026-12-19T15:00:00Z"
    assert a["rows"][1]["timestamp"] == "2026-12-19T15:00:00Z"


@pytest.mark.parametrize(
    "value,needle",
    [
        ("2026-12-19T10:00:00+05:99", "timestamp"),
        ("2026-12-19T10:00:00 CST", "timestamp"),
        ("2026-12-19T10:00:00", "offset"),
        ("2026-12-19", "offset"),
        ("2026-12-19T25:00:00+00:00", "timestamp"),
    ],
)
def test_missing_or_bad_timezone_refused_plainly(tmp_path, capsys, value, needle):
    source = write_json(tmp_path, [row(timestamp=value)])
    out = tmp_path / "report.json"
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, needle, tmp_path=tmp_path)
    assert not out.exists()


def test_future_date_refused_plainly_before_write(tmp_path, capsys):
    source = write_json(tmp_path, [row(timestamp="2999-01-01T00:00:00+00:00")])
    out = tmp_path / "report.json"
    old = b'{"old": true}\n'
    out.write_bytes(old)
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, "future", tmp_path=tmp_path)
    assert out.read_bytes() == old


# 4. Guards


def test_sell_larger_than_holding_refused_before_write(tmp_path, capsys):
    rows = [
        row(timestamp="2026-12-19T09:00:00+00:00", side="buy", qty=1),
        row(timestamp="2026-12-19T10:00:00+00:00", side="sell", qty=2),
    ]
    source = write_json(tmp_path, rows)
    out = tmp_path / "report.json"
    old = b'{"old": "kept"}\n'
    out.write_bytes(old)
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, "sell exceeds position", tmp_path=tmp_path)
    assert out.read_bytes() == old


def test_position_never_goes_negative_at_any_point(tmp_path):
    rows = [
        row(timestamp="2026-12-19T09:00:00+00:00", side="sell", qty=1),
        row(timestamp="2026-12-19T10:00:00+00:00", side="buy", qty=2),
    ]
    with pytest.raises(LedgerError) as excinfo:
        ledger.process_file(write_json(tmp_path, rows), tmp_path / "out.json", now=NOW)
    assert "sell exceeds position" in str(excinfo.value)
    assert not (tmp_path / "out.json").exists()


@pytest.mark.parametrize("field", ["fee", "deposit"])
def test_fee_or_deposit_larger_than_trade_refused(tmp_path, capsys, field):
    rows = [row(qty=1, price=10, **{field: 10.01})]
    source = write_json(tmp_path, rows)
    out = tmp_path / "report.json"
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert_plain_error(code, stdout, stderr, f"{field} exceeds trade", tmp_path=tmp_path)
    assert not out.exists()


def test_fee_equal_to_trade_is_allowed(tmp_path):
    report = ledger.process_file(
        write_json(tmp_path, [row(qty=1, price=10, fee=10, deposit=10)]), now=NOW
    )
    assert report["totals"]["net"] == "0.00"


# 5. Writes


def test_two_writers_at_once_end_with_one_complete_report(tmp_path):
    out = tmp_path / "report.json"
    out.write_text('{"old": true}\n', encoding="utf-8")
    reports = [
        {"status": "OK", "writer": n, "rows": [], "padding": "x" * 4000}
        for n in range(4)
    ]
    candidates = {ledger.report_text(r).encode() for r in reports}
    old = out.read_bytes()
    barrier = threading.Barrier(len(reports))

    def worker(report):
        barrier.wait()
        ledger.write_report(report, out)

    threads = [threading.Thread(target=worker, args=(r,)) for r in reports]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    final = out.read_bytes()
    assert final in candidates | {old}
    json.loads(final)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["report.json"]


@pytest.mark.parametrize("target", ["fsync", "replace"])
def test_full_disk_leaves_old_report_and_no_temp(tmp_path, target):
    out = tmp_path / "report.json"
    old = b'{"old": "whole"}\n'
    out.write_bytes(old)
    error = OSError(errno.ENOSPC, "No space left on device")
    with mock.patch.object(ledger.os, target, side_effect=error):
        with pytest.raises(LedgerError) as excinfo:
            ledger.write_report({"status": "NEW"}, out)
    assert "cannot write report" in str(excinfo.value)
    assert out.read_bytes() == old
    assert sorted(p.name for p in tmp_path.iterdir()) == ["report.json"]


def test_read_only_folder_refuses_and_old_report_stays_readable(tmp_path, capsys):
    out = tmp_path / "report.json"
    old = b'{"old": "readable"}\n'
    out.write_bytes(old)
    source = write_json(tmp_path, [row()])
    if os.geteuid() == 0:
        pytest.skip("root can write in a read-only folder")
    tmp_path.chmod(0o555)
    try:
        code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
        assert_plain_error(code, stdout, stderr, "cannot write report", tmp_path=tmp_path)
        assert out.read_bytes() == old
        assert sorted(p.name for p in tmp_path.iterdir()) == ["report.json", "trades.json"]
    finally:
        tmp_path.chmod(0o755)


# 6. Hostile text


@pytest.mark.parametrize(
    "overrides",
    [
        {"symbol": HOSTILE},
        {"symbol": "A" * 5000},
        {"note": HOSTILE},
        {"note": "B" * 5000},
        {"note": "line1\nline2"},
    ],
)
def test_hostile_symbol_or_note_refused_without_raw_echo(tmp_path, capsys, overrides):
    source = write_json(tmp_path, [row(**overrides)])
    out = tmp_path / "report.json"
    code, stdout, stderr = run_cli(capsys, str(source), "--output", str(out))
    assert code != 0
    assert stdout == ""
    lines = stderr.strip().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("Error: ")
    assert "Traceback" not in stderr
    assert not out.exists()
    combined = stdout + stderr
    for raw in ("$(touch pwned)", "`echo hi`", "@mention", "A" * 100, "B" * 100):
        assert raw not in combined


def test_quoted_note_is_not_echoed_raw_in_report(tmp_path):
    note = 'he said "hello" and it\'s fine'
    report = ledger.process_file(write_json(tmp_path, [row(note=note)]), now=NOW)
    text = ledger.report_text(report)
    assert note not in text
    assert "note" not in report["rows"][0]


def test_ledger_has_no_shell_or_order_path():
    source = (ROOT / "apollyon_trader" / "ledger.py").read_text(encoding="utf-8")
    for forbidden in ("subprocess", "os.system", "shell=True", "urlopen", "submit_order", "submit_bracket"):
        assert forbidden not in source


# 7. Output


def test_two_runs_same_input_print_same_bytes(tmp_path, capsys):
    source = write_json(tmp_path, [row()])
    out = tmp_path / "report.json"
    first = run_cli(capsys, str(source), "--output", str(out))
    first_file = out.read_bytes()
    second = run_cli(capsys, str(source), "--output", str(out))
    assert first == second
    assert first[0] == 0
    assert first[2] == ""
    assert first[1].encode("utf-8") == first_file == out.read_bytes()


def test_report_and_error_have_no_local_path_token_or_account(tmp_path, capsys):
    source = write_json(tmp_path, [row(note=f"{TOKEN} {ACCOUNT}")], name="input.json")
    report = ledger.process_file(source, now=NOW)
    report_bytes = ledger.report_text(report)
    for secret in (str(tmp_path), "/tmp/", "/workspace/", TOKEN, ACCOUNT, "ghp_"):
        assert secret not in report_bytes
    out = tmp_path / "out.json"
    bad = write_json(tmp_path, [row(symbol=HOSTILE)], name="bad.json")
    code, stdout, stderr = run_cli(capsys, str(bad), "--output", str(out))
    assert code != 0
    text = stdout + stderr
    assert str(tmp_path) not in text
    assert "/tmp/" not in text
    assert "/workspace/" not in text
    assert TOKEN not in text
    assert ACCOUNT not in text


# 8. CI wiring, guard and real order switch


def test_ci_wiring_and_guard_rules_are_present():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "jobs:\n  test:" in workflow
    assert "pytest -q" in workflow
    money_source = (ROOT / "apollyon_trader" / "money.py").read_text(encoding="utf-8")
    risk_source = (ROOT / "apollyon_trader" / "risk.py").read_text(encoding="utf-8")
    ledger_source = (ROOT / "apollyon_trader" / "ledger.py").read_text(encoding="utf-8")
    assert "ROUNDING = ROUND_HALF_UP" in money_source
    assert "rounding=ROUNDING" in money_source
    assert "round_money" in ledger_source
    assert "round_money(" in risk_source or "floor_shares(" in risk_source
    for guard in ("sell exceeds position", "fee exceeds trade", "deposit exceeds trade"):
        assert guard in ledger_source
    assert "held < qty" in risk_source
    assert "tempfile.mkstemp" in ledger_source
    assert "os.fsync" in ledger_source
    assert "os.replace(tmp, target)" in ledger_source


def test_no_real_order_without_explicit_switch(monkeypatch):
    with pytest.raises(RuntimeError):
        AlpacaBroker(
            type("S", (), {"paper": False, "allow_live": False})(),
            client=object(),
        )
    settings = type("S", (), {"paper": True, "allow_live": False})()
    broker = AlpacaBroker(settings, client=object())
    assert broker is not None
    # The ledger helper never builds or calls a broker; it only reads and writes files.
    source = (ROOT / "apollyon_trader" / "ledger.py").read_text(encoding="utf-8")
    assert "AlpacaBroker" not in source
    assert "alpaca_adapter" not in source
