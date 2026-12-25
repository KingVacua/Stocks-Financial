# Requirements Install Audit

Cause: the `.github/workflows/ci.yml` `test` job installed only
`pytest==9.2.0` and never installed the pinned packages in `requirements.txt`
(`alpaca-py==0.45.0` and `pytest==9.2.0`). The job could pass while never
exercising the real `alpaca-py` package. P99 pinned the file, but no CI step
installed it.

Evidence: the newest green CI run on main before the fix was run `51778024132`
at `6c8e0cb051ab4fc14ee60a1e8909c553052770d8` (PR #31 merge). Its `test` job
ran `pip install pytest==9.2.0` and then `pytest -q`; it did not run
`pip install -r requirements.txt`. The tests pass without `alpaca-py` because
`tests/test_hardening.py` replaces the module with a fake one. In a clean
virtual environment with Python 3.12, `python -m pip install -r requirements.txt`
installed `alpaca-py==0.45.0` and `pytest==9.2.0`, and `pytest -q` passed 184
tests and 4 subtests.

Fixed by: added one step, `python -m pip install -r requirements.txt`, to the
`test` job in `.github/workflows/ci.yml`, before `pytest -q`. The existing
Python 3.11 setup step and pinned actions are reused and unchanged. No other
workflow changed. No test or check was weakened or skipped.

Prevention rule: a test job that runs `pytest` must install the repository's
pinned `requirements.txt` in the same Python environment before the test
command. Keep every direct requirement pinned with `==` and run
`python3 scripts/check_requirements.py` when `requirements.txt` changes. This
repository keeps no `plans/knowledge/ci-causes.md`; this audit is its CI cause
note, and the shared note is K-113 in `KingVacua/pre-push-audit`.

Local proof:

- `python -m pip install -r requirements.txt` in a clean Python 3.12 virtual
  environment installed `alpaca-py==0.45.0` and `pytest==9.2.0`.
- `pytest -q` passed 184 tests and 4 subtests.
- `python3 scripts/check_requirements.py` printed `requirements check: clean`.
- `bash hooks/pre-push-audit.sh --check` passed.
