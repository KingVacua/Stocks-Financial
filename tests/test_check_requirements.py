"""Tests for the requirements pin check (P99/P3)."""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_requirements as cr  # noqa: E402


class CheckRequirementsTest(unittest.TestCase):
    def test_bare_alpaca_py_fails(self):
        findings = cr.check_text("alpaca-py\n")
        self.assertEqual(len(findings), 1)
        self.assertIn("requirements.txt:1", findings[0])
        self.assertIn("alpaca-py", findings[0])
        self.assertIn("has no version", findings[0])

    def test_ranged_alpaca_py_fails(self):
        findings = cr.check_text("alpaca-py>=0.1\n")
        self.assertEqual(len(findings), 1)
        self.assertIn("requirements.txt:1", findings[0])
        self.assertIn("alpaca-py>=0.1", findings[0])
        self.assertIn("not pinned with ==", findings[0])

    def test_other_range_operators_fail(self):
        for line in ("alpaca-py~=0.45", "pytest<10", "pytest!=9.2.0", "alpaca-py==0.4.*"):
            with self.subTest(line=line):
                findings = cr.check_text(line + "\n")
                self.assertEqual(len(findings), 1)
                self.assertIn("not pinned with ==", findings[0])

    def test_exact_pins_and_comments_pass(self):
        text = "# pins\n\nalpaca-py==0.45.0\npytest==9.2.0  # test runner\n"
        self.assertEqual(cr.check_text(text), [])

    def test_file_and_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = os.path.join(tmp, "requirements.txt")
            with open(good, "w", encoding="utf-8") as handle:
                handle.write("alpaca-py==0.45.0\npytest==9.2.0\n")
            self.assertEqual(cr.check_file(good), [])
            self.assertEqual(cr.main([good]), 0)

            bad = os.path.join(tmp, "bad.txt")
            with open(bad, "w", encoding="utf-8") as handle:
                handle.write("alpaca-py>=0.1\n")
            findings = cr.check_file(bad)
            self.assertEqual(len(findings), 1)
            self.assertEqual(cr.main([bad]), 1)
            self.assertEqual(cr.main([os.path.join(tmp, "missing.txt")]), 2)

    def test_repository_requirements_are_pinned(self):
        findings = cr.check_file(os.path.join(ROOT, "requirements.txt"))
        self.assertEqual(findings, [])
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("alpaca-py==0.45.0", text)
        self.assertIn("pytest==9.2.0", text)


if __name__ == "__main__":
    unittest.main()
