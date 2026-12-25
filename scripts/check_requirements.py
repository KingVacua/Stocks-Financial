#!/usr/bin/env python3
"""Fail when requirements.txt has an unpinned or ranged requirement (P99/P3).

Every requirement in requirements.txt must use an exact ``==`` pin. A bare
package name (``alpaca-py``) or a range such as ``alpaca-py>=0.1`` fails with
the file, line and package name so the pin is easy to add.

Usage:
    python3 scripts/check_requirements.py [path-to-requirements.txt]

Exit codes: 0 clean, 1 findings, 2 cannot read the file.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_REQUIREMENTS = os.path.join(ROOT, "requirements.txt")
NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[A-Za-z0-9._,-]+\])?\s*(.*)$")
EXACT_RE = re.compile(r"^==[A-Za-z0-9][A-Za-z0-9._+!-]*$")


def check_line(raw, number=1, filename="requirements.txt"):
    """Return one finding string for one line, or an empty string."""
    line = str(raw or "").split("#", 1)[0].strip()
    if not line:
        return ""
    if line.startswith("-"):
        return ""
    match = NAME_RE.match(line)
    if not match:
        return "%s:%d: requirement %r is not a plain package requirement. Pin it as package==<version>." % (
            filename,
            number,
            line,
        )
    name, rest = match.group(1), match.group(2).strip()
    if not rest:
        return "%s:%d: requirement %s has no version. Pin it as %s==<version>." % (
            filename,
            number,
            line,
            name,
        )
    if not EXACT_RE.match(rest):
        return "%s:%d: requirement %s is not pinned with ==. Use %s==<version>." % (
            filename,
            number,
            line,
            name,
        )
    return ""


def check_text(text, filename="requirements.txt"):
    """Return findings for every unpinned or ranged requirement in text."""
    findings = []
    for number, raw in enumerate(str(text or "").splitlines(), 1):
        finding = check_line(raw, number, filename)
        if finding:
            findings.append(finding)
    return findings


def check_file(path):
    """Return findings for one requirements file. Raise OSError on read error."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return check_text(text, filename=os.path.basename(path) or "requirements.txt")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fail on unpinned or ranged requirements (P99/P3).")
    parser.add_argument("path", nargs="?", default=DEFAULT_REQUIREMENTS)
    args = parser.parse_args(argv)
    try:
        findings = check_file(args.path)
    except OSError as error:
        print("error: cannot read %s: %s" % (args.path, error), file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    if findings:
        return 1
    print("requirements check: clean (exact == pins)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
