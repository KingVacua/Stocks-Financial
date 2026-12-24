# Stocks-Financial

VacuaInterval / Apollyon governed trading system.

Status: scaffold in review. See `docs/BLUEPRINT.md` for the blueprint. The risk
core, Alpaca paper adapter and webhook alerts are in `apollyon_trader/`.

Paper trading only until the documented gates in docs/BLUEPRINT.md are passed.

## Status snapshots

`main` is protected. The self-check workflow writes its status snapshots to the
unprotected `status` branch, never to `main`:

- [status/health.json](https://raw.githubusercontent.com/KingVacua/Stocks-Financial/status/status/health.json)
- [status/heal.json](https://raw.githubusercontent.com/KingVacua/Stocks-Financial/status/status/heal.json)

See also [status/README.md](status/README.md).

