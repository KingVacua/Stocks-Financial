# Risk Policy

- Risk per trade: 1% of equity (RISK_PER_TRADE). Shares = equity * risk / (entry - stop), capped by MAX_POSITION_PCT.
- Every buy must carry a stop.
- Max order notional, max open positions, max orders per minute, max daily loss (default 2%).
- Kill switch trips on daily loss breach, repeated errors or losing streak. It blocks all new orders and sends a critical webhook alert. Only a manual reset clears it.
- Live trading requires ALPACA_PAPER=false AND ALLOW_LIVE=true AND owner approval after the paper gate in BLUEPRINT.md.
