"""Bounded trade ledger helper.

Reads one .json or .csv trade file, checks every row and every running guard
before any write, then prints or atomically replaces one deterministic JSON
report. It never calls a broker, shell, or network and it never places orders.
"""
from datetime import datetime, timezone
from decimal import Decimal, DecimalException
import csv
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from .money import format_money, format_qty, round_money, to_decimal

REQUIRED_FIELDS = (
    "timestamp", "symbol", "side", "qty", "price", "fee", "deposit", "note",
)
MAX_FILE_BYTES = 1024 * 1024
MAX_QTY = Decimal("1000000")
MAX_PRICE = Decimal("1000000000")
MAX_AMOUNT = Decimal("1000000000")
MAX_NOTE_CHARS = 1000
MAX_QTY_DECIMALS = 9
SYMBOL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9.-]{0,9}$")


class LedgerError(ValueError):
    """A plain refusal that must not echo raw hostile input."""


def _parse_timestamp(value, row_no, now):
    if not isinstance(value, str) or not value.strip():
        raise LedgerError(f"row {row_no}: timestamp must be an ISO-8601 text value")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    if "T" not in text and " " not in text:
        raise LedgerError(f"row {row_no}: timestamp needs a time and timezone offset")
    time_part = text.split("T", 1)[1] if "T" in text else text.split(" ", 1)[1]
    sign = max(time_part.rfind("+"), time_part.rfind("-"))
    if sign == -1:
        raise LedgerError(f"row {row_no}: timestamp needs a timezone offset")
    offset = time_part[sign:]
    match = re.fullmatch(r"([+-])(\d{2})(?::?(\d{2}))?", offset)
    if not match or int(match.group(2)) > 23 or int(match.group(3) or 0) > 59:
        raise LedgerError(f"row {row_no}: timestamp has an invalid timezone offset")
    try:
        parsed = datetime.fromisoformat(text)
    except (ValueError, OverflowError):
        raise LedgerError(f"row {row_no}: timestamp is not a valid ISO-8601 date") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise LedgerError(f"row {row_no}: timestamp needs a timezone offset")
    utc = parsed.astimezone(timezone.utc)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if utc > now.astimezone(timezone.utc):
        raise LedgerError(f"row {row_no}: timestamp is in the future")
    return utc


def _number(value, row_no, field, from_json):
    if from_json:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise LedgerError(f"row {row_no}: {field} must be a number")
    else:
        if not isinstance(value, str) or not value.strip():
            raise LedgerError(f"row {row_no}: {field} must be a number")
    try:
        return to_decimal(value)
    except (ValueError, DecimalException):
        raise LedgerError(f"row {row_no}: {field} must be a finite number") from None


def _validate_row(raw, row_no, from_json, now):
    timestamp = _parse_timestamp(raw.get("timestamp"), row_no, now)
    symbol = raw.get("symbol")
    if not isinstance(symbol, str) or not SYMBOL_RE.fullmatch(symbol):
        raise LedgerError(f"row {row_no}: symbol is invalid")
    side = raw.get("side")
    if not isinstance(side, str) or side not in ("buy", "sell"):
        raise LedgerError(f"row {row_no}: side must be buy or sell")

    qty = _number(raw.get("qty"), row_no, "qty", from_json)
    if qty <= 0:
        raise LedgerError(f"row {row_no}: qty must be positive")
    if qty > MAX_QTY:
        raise LedgerError(f"row {row_no}: qty is too large")
    if qty.as_tuple().exponent < -MAX_QTY_DECIMALS:
        raise LedgerError(f"row {row_no}: qty has too many decimal places")

    price = _number(raw.get("price"), row_no, "price", from_json)
    if price <= 0:
        raise LedgerError(f"row {row_no}: price must be positive")
    if price > MAX_PRICE:
        raise LedgerError(f"row {row_no}: price is too large")
    price = round_money(price)
    if price <= 0:
        raise LedgerError(f"row {row_no}: price is too small after cent rounding")

    fee = _number(raw.get("fee"), row_no, "fee", from_json)
    if fee < 0:
        raise LedgerError(f"row {row_no}: fee must not be negative")
    if fee > MAX_AMOUNT:
        raise LedgerError(f"row {row_no}: fee is too large")
    fee = round_money(fee)

    deposit = _number(raw.get("deposit"), row_no, "deposit", from_json)
    if deposit < 0:
        raise LedgerError(f"row {row_no}: deposit must not be negative")
    if deposit > MAX_AMOUNT:
        raise LedgerError(f"row {row_no}: deposit is too large")
    deposit = round_money(deposit)

    note = raw.get("note")
    if not isinstance(note, str):
        raise LedgerError(f"row {row_no}: note must be text")
    if len(note) > MAX_NOTE_CHARS:
        raise LedgerError(f"row {row_no}: note is too long")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in note):
        raise LedgerError(f"row {row_no}: note has control characters")
    if any(ch in note for ch in "$`"):
        raise LedgerError(f"row {row_no}: note has forbidden characters")

    trade_value = round_money(qty * price)
    if fee > trade_value:
        raise LedgerError(f"row {row_no}: fee exceeds trade")
    if deposit > trade_value:
        raise LedgerError(f"row {row_no}: deposit exceeds trade")

    return {
        "timestamp": timestamp,
        "symbol": symbol,
        "side": side,
        "qty": qty,
        "price": price,
        "fee": fee,
        "deposit": deposit,
        "note": note,
        "gross": trade_value,
    }


def _parse_json_rows(text, now):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise LedgerError("input is not valid JSON") from None
    if isinstance(data, dict):
        if set(data) != {"trades"}:
            raise LedgerError("input JSON object must contain only trades")
        data = data["trades"]
    if not isinstance(data, list):
        raise LedgerError("input JSON must be a list of rows")
    if not data:
        raise LedgerError("input has no rows")
    parsed = []
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            raise LedgerError(f"row {index}: must be an object")
        keys = set(item)
        missing = [field for field in REQUIRED_FIELDS if field not in keys]
        if missing:
            raise LedgerError(f"row {index}: missing column {missing[0]}")
        if keys - set(REQUIRED_FIELDS):
            raise LedgerError(f"row {index}: extra column")
        parsed.append(_validate_row(item, index, True, now))
    return parsed


def _parse_csv_rows(text, now):
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        raise LedgerError("input is not valid CSV") from None
    if not rows:
        raise LedgerError("input has no rows")
    header = rows[0]
    if not header or all(not cell.strip() for cell in header):
        raise LedgerError("input CSV header is blank")
    if len(header) != len(set(header)):
        raise LedgerError("input CSV header has duplicate column")
    missing = [field for field in REQUIRED_FIELDS if field not in header]
    if missing:
        raise LedgerError(f"input CSV missing column {missing[0]}")
    if set(header) - set(REQUIRED_FIELDS):
        raise LedgerError("input CSV has extra column")
    data_rows = rows[1:]
    if not data_rows:
        raise LedgerError("input has no rows")
    parsed = []
    for index, cells in enumerate(data_rows, 1):
        if not cells or all(not cell.strip() for cell in cells):
            raise LedgerError(f"row {index}: blank row")
        if len(cells) != len(header):
            raise LedgerError(f"row {index}: wrong number of columns")
        mapping = dict(zip(header, cells))
        parsed.append(_validate_row(mapping, index, False, now))
    return parsed


def _load_rows(path, now):
    source = Path(path)
    try:
        if not source.exists():
            raise LedgerError("input file does not exist")
        if not source.is_file():
            raise LedgerError("input is not a regular file")
        size = source.stat().st_size
    except OSError as exc:
        raise LedgerError(f"input cannot be read ({type(exc).__name__})") from None
    if size > MAX_FILE_BYTES:
        raise LedgerError("input file is too large")
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise LedgerError(f"input cannot be read ({type(exc).__name__})") from None
    if not raw.strip():
        raise LedgerError("input file is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise LedgerError("input is not valid UTF-8") from None
    suffix = source.suffix.lower()
    if suffix == ".json":
        return _parse_json_rows(text, now)
    if suffix == ".csv":
        return _parse_csv_rows(text, now)
    raise LedgerError("input must be a .json or .csv file")


def _utc_text(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _build_report(rows, now):
    ordered = sorted(
        rows,
        key=lambda r: (
            r["timestamp"], r["symbol"], r["side"], r["qty"], r["price"],
            r["fee"], r["deposit"], r["note"],
        ),
    )
    holdings = {}
    report_rows = []
    total_gross = Decimal("0.00")
    total_fees = Decimal("0.00")
    total_deposits = Decimal("0.00")
    total_net = Decimal("0.00")
    for index, item in enumerate(ordered, 1):
        symbol = item["symbol"]
        qty = item["qty"]
        held = holdings.get(symbol, Decimal("0"))
        if item["side"] == "buy":
            held = held + qty
        else:
            if qty > held:
                raise LedgerError(f"row {index}: sell exceeds position for {symbol}")
            held = held - qty
            if held < 0:
                raise LedgerError(f"row {index}: position goes negative for {symbol}")
        holdings[symbol] = held
        gross = item["gross"]
        fee = item["fee"]
        deposit = item["deposit"]
        net = gross - fee
        total_gross += gross
        total_fees += fee
        total_deposits += deposit
        total_net += net
        report_rows.append({
            "timestamp": _utc_text(item["timestamp"]),
            "symbol": symbol,
            "side": item["side"],
            "qty": format_qty(qty),
            "price": format_money(item["price"]),
            "fee": format_money(fee),
            "deposit": format_money(deposit),
            "gross": format_money(gross),
            "net": format_money(net),
            "position_after": format_qty(held),
        })
    return {
        "rows": report_rows,
        "totals": {
            "gross": format_money(total_gross),
            "fees": format_money(total_fees),
            "deposits": format_money(total_deposits),
            "net": format_money(total_net),
        },
        "positions": {symbol: format_qty(qty) for symbol, qty in sorted(holdings.items())},
        "status": "OK",
    }


def report_text(report):
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def write_report(report, target_path):
    target = Path(target_path)
    parent = target.parent if str(target.parent) else Path(".")
    if not parent.is_dir():
        raise LedgerError("output folder is missing")
    text = report_text(report)
    tmp = None
    try:
        fd, name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(parent)
        )
        tmp = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
        tmp = None
    except OSError as exc:
        detail = exc.strerror or "write error"
        raise LedgerError(
            f"cannot write report ({type(exc).__name__}: {detail})"
        ) from None
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def process_file(input_path, output_path=None, now=None):
    rows = _load_rows(input_path, now)
    report = _build_report(rows, now)
    if output_path is not None:
        write_report(report, output_path)
    return report


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["-h"], ["--help"]):
        print("usage: ledger <input.json|input.csv> [--output output.json]")
        return 0
    if len(args) == 1:
        input_path, output_path = args[0], None
    elif len(args) == 3 and args[1] == "--output":
        input_path, output_path = args[0], args[2]
    else:
        print("Error: usage: ledger <input.json|input.csv> [--output output.json]", file=sys.stderr)
        return 2
    try:
        report = process_file(input_path, output_path=output_path)
    except LedgerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(report_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
