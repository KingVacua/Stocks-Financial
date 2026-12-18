# Risk Hardening Audit

Adversarial audit of `apollyon_trader/config.py`, `risk.py`, `alerts.py`,
`alpaca_adapter.py` and `main.py`. No documented strategy, threshold or trading
rule was changed. Tests use fake clients, fake environment values and temp
directories; no test makes a real network call.

| Risk | Checked | Status |
| --- | --- | --- |
| Missing required config value names the setting and exits nonzero with no network or order | `tests/test_hardening.py` config cases via `main()` with `urlopen` blocked | fixed |
| Empty or whitespace config values are refused as one plain line naming the setting | Config tests cover keys, secret and numeric values | fixed |
| Wrong-type config values are refused | Numeric and mode string cases | fixed |
| Negative or zero risk money limits are refused | `RISK_PER_TRADE`, `MAX_POSITION_PCT`, `MAX_DAILY_LOSS_PCT` env cases and direct `Settings` validation | fixed |
| Percentage above 100 is refused | `MAX_POSITION_PCT=1.01` and `MAX_DAILY_LOSS_PCT=101` env cases | fixed |
| Unknown mode is refused | Strict boolean parsing for `ALPACA_PAPER` and `ALLOW_LIVE` | fixed |
| Placeholder-looking Alpaca key is refused | Placeholder patterns in `Settings.from_env()` | fixed |
| Config refusal prints no key, secret, webhook URL or traceback | Output assertions on all refusal cases | fixed |
| Dry run with no Alpaca keys places no order and writes no file | `main()` dry-run test with broker constructor blocked and temp cwd | fixed |
| Live mode without `ALLOW_LIVE=true` is blocked before any alert or broker call | `Settings.from_env()` check plus `main()` live-block test | fixed |
| Zero, negative, NaN, infinity, string, None, bool and extreme prices/amounts are refused or safely refused | `RiskGate.approve` matrix and `position_size` matrix | fixed |
| Buy stop and sell position inputs are validated | `RiskGate` stop/position tests | pass |
| Exact-at-limit order value passes, including `0.1 + 0.2` float noise | Decimal notional comparison with tiny ULP tolerance | fixed |
| One cent over limit is refused | `RiskGate` notional tests | fixed |
| Sub-cent or rounded-over-limit order cannot slip through | `1000.004` and `0.3000000001` cases | fixed |
| Invalid risk limits (NaN, infinity, negative, zero, wrong type) never allow an order or crash | `RiskGate` limit matrix | fixed |
| Position size never returns negative, zero for valid input, or NaN and never overflows | `position_size` safe arithmetic and overflow tests | fixed |
| Kill switch bad pnl or bad limits do not traceback | `record_trade`/`record_error` hardening tests | fixed |
| Missing webhook logs one plain line and never crashes | Alert missing-webhook test | fixed |
| Failing send, timeout, HTTP error and non-200 answer log one plain line without secrets or URL | Alert failure matrix and log assertions | fixed |
| Same event is never sent twice, including after a failed attempt | In-memory event dedup keyed by destination and event, recorded before send | fixed |
| Repeated kill-switch trip alerts only once | Kill-switch repeated-trip test | pass |
| Bad webhook URL refusal does not print the URL or secret | Refusal log test | fixed |
| Broker account answer missing field or malformed equity/positions is refused | Fake-client adapter tests | fixed |
| Non-JSON body, error status, timeout and dropped connection become safe `BrokerError` refusals | Adapter failure matrix asserts no endpoint or secret in the error | fixed |
| Rejected order, missing order id, or rejected status leaves no local order state | Adapter submit tests and temp cwd check | fixed |
| Main broker failure exits nonzero with one plain line and no key/endpoint | Fake broker failure test | fixed |
| Main with valid broker account never calls `submit_bracket` | Fake broker success test | fixed |
| No test or refusal path writes files outside temp folder | Temp-cwd checks and tests use no file writes | pass |
| No test makes a real network call | `urlopen` blocked in config/main paths; adapter uses injected fake clients | pass |
