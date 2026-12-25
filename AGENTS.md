# AGENTS.md - KingVacua/Stocks-Financial

## Process rules

- Work on a branch; never commit to `main`.
- Open a pull request; merge only when every job passed (green). Never merge red.
- Never weaken, skip or remove a check, a rule or a gate count.
- Every dependency in `requirements.txt` is pinned with `==` (prevention rule P99/P3); `python3 scripts/check_requirements.py` must pass.
- Leave deploy workflows, other workflows and branch protection alone unless the task names them.
- This repository has no `plans/knowledge/ci-causes.md`; record every CI cause in `docs/audits/` and in the pull request that fixes it.
- Paper trading only until the gates in `docs/BLUEPRINT.md` pass. Never commit a key or a live broker endpoint.
- No bypass, no token in argv, no force-push, no `--no-verify` in CI.

## Local checks before push

- Tests: `pip install -r requirements.txt` then `pytest -q`
- Requirements pins: `python3 scripts/check_requirements.py`
- Audit: `bash hooks/pre-push-audit.sh --check`

## When a job fails

- Read the failing job log, then reproduce the failure with `pytest -q` or `bash hooks/pre-push-audit.sh --check`.
- Fix the cause, never silence the job, then push and wait for every job to pass.

## Required checks on main

- `test` and `secrets` (`.github/workflows/ci.yml`), `audit` (`.github/workflows/pre-push-audit.yml`).
