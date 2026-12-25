# Requirements Pinning Audit

Cause: `requirements.txt` listed `alpaca-py` and `pytest` with no version.
That broke prevention rule P3 (pip requirements use `==`) and let a new release
change the build without a change in this repository.

Evidence: the newest green run on main before the fix was run `51751906544`
(CI, `585773ed42e00f64c7b81d0061ec3628fc0739c8`). Its test job log installs
`pytest==9.2.0`. It does not install `requirements.txt` and there is no lock
or freeze file in the repository, so the log has no exact `alpaca-py` version.
A throwaway virtual environment installed the current release with
`python3 -m pip install alpaca-py`; pip selected `alpaca-py==0.45.0`. The
official `alpaca_py-0.45.0-py3-none-any.whl` and its dependencies also resolve
for Python 3.11 with `pip download --python-version 3.11`.

Fixed pins in `requirements.txt`:

```text
alpaca-py==0.45.0
pytest==9.2.0
```

Prevention rule P99 (checking the P3 rule on the requirements file):
`scripts/check_requirements.py` fails with exit code 1 on a bare requirement
(`alpaca-py`) or a ranged requirement (`alpaca-py>=0.1`), prints the file,
line and package name, and exits 2 when the file cannot be read.
`tests/test_check_requirements.py` proves both failures, proves exact pins
pass, and checks this repository's `requirements.txt`; the `test` job in
`.github/workflows/ci.yml` runs `pytest -q`, so an unpinned change now fails
CI. This audit is the knowledge entry for the cause and the prevention rule
because this repository keeps no `plans/knowledge/ci-causes.md`.

Local proof:

- `pip install -r requirements.txt` in a clean virtual environment installs
  `alpaca-py==0.45.0` and `pytest==9.2.0`.
- `pytest -q` passes.
- `python3 scripts/check_requirements.py` prints `requirements check: clean`.
- `bash hooks/pre-push-audit.sh --check` passes.
