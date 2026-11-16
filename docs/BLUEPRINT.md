# Apollyon Trading Blueprint (VacuaInterval)

Owner: Vacua. Mission: a governed, automated trading system that is hands-off day to day while the owner keeps control of the account, keys and limits. Profit is never assumed.

## Principles
- Risk first: the risk gate and kill switch exist before any strategy.
- AI proposes, deterministic rules decide every order.
- Capital is earned in stages: backtest -> paper -> small live -> larger live.
- Backtest and live share the same entry/exit code.
- Keys only in secrets storage, trade-only, no withdrawal permission.
- Log every signal, order, halt and reason.

## Layers
1. Data and awareness: prices, news (Alpaca News API), social (Reddit API, low weight), on-chain (Dune/Glassnode free tiers).
2. Strategies and signal ensemble.
3. Quality control: walk-forward validation, paper gate, reconciliation.
4. Quantity control: 1% risk sizing, position/order caps, daily loss limit, exposure cap, rate limits.
5. Execution: Alpaca adapter, paper by default.
6. Watchdog and kill switch (independent of trading logic).
7. Telemetry, webhook alerts, weekly report, tax lot log.

## Roadmap and gates
0 Foundation (CI green, no secrets) -> 1 Safety core (kill switch tested) -> 2 Paper execution (orders reconcile) -> 3 Research harness (worst-window test) -> 4 Awareness layer -> 5 Ensemble/evaluator-optimizer -> 6 Paper record (~3 months, 100+ trades; owner approves) -> 7 Small live (~0.5% risk/trade) -> 8 Scale.

## Alpaca Basic plan limits this scaffold respects
- Trading API: 200 calls/minute per account. The adapter budgets 180/min.
- Market data (free): real-time IEX, 15-minute delayed SIP, 30 websocket symbols.
- Paper account starts at $100k and can be reset.

## Reality checks
Most retail day traders lose money. Stops can gap. Backtests can overfit. Wash-sale rules can span accounts; keep lot logs and use a tax professional. This is a project plan, not financial, tax or legal advice.
