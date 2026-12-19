# Risk Policy

- Risk per trade: 1% of equity (RISK_PER_TRADE). Shares = equity * risk / (entry - stop), capped by MAX_POSITION_PCT.
- Every buy must carry a stop.
- Max order notional, max open positions, max orders per minute, max daily loss (default 2%).
- Kill switch trips on daily loss breach, repeated errors or losing streak. It blocks all new orders and sends a critical webhook alert. Only a manual reset clears it.
- Live trading requires ALPACA_PAPER=false AND ALLOW_LIVE=true AND owner approval after the paper gate in BLUEPRINT.md.
- Rounding rule in force: money values use `Decimal` and round half-up to cents through `apollyon_trader/money.py` (`ROUNDING = ROUND_HALF_UP`). The ledger rounds each line's price, fee and deposit before multiplying, then sums those rounded line parts, so totals never drift from their parts. Quantities keep up to 9 decimals exactly and are never silently rounded. Whole-share position sizing floors the exact Decimal share count; absurd overflow values return 0.
- The existing risk, config and broker money fields stay Python floats for compatibility. The ledger converts inputs with `Decimal(str(value))` before rounding or adding.
- `apollyon_trader/ledger.py` is a bounded trade-file helper (`.json` list or `{"trades": [...]}`, or `.csv` with exact columns `timestamp,symbol,side,qty,price,fee,deposit,note`). It requires aware ISO-8601 timestamps, refuses future rows, sorts UTC rows deterministically, refuses oversells/negative positions and fees/deposits above trade value before any write, rejects hostile or oversized text, omits notes from reports, and replaces the output file atomically. It never calls a broker, shell or network.
