"""The distributable skill builds, is self-contained, and runs outside the repo."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_skill", REPO / "scripts" / "build_skill.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSkillBundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        cls.zip_path = _load_builder().build(cls.out / "dist")
        # Unpack somewhere unrelated to the repo, as a buyer would.
        cls.installed = cls.out / "installed"
        with zipfile.ZipFile(cls.zip_path) as archive:
            archive.extractall(cls.installed)
        cls.skill = cls.installed / "personal-finance-agent"

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        # -I: isolated mode, so nothing from the repo or the environment leaks in.
        return subprocess.run(
            [sys.executable, "-I", str(self.skill / "scripts" / "pfa.py"), *args],
            capture_output=True, text=True, timeout=60, cwd=self.out,
        )

    def test_contains_license_and_required_files(self) -> None:
        for relative in ("SKILL.md", "LICENSE", "scripts/pfa.py",
                         "lib/personal_finance_agent/cli.py", "data/sample/transactions.csv"):
            self.assertTrue((self.skill / relative).is_file(), relative)
        license_text = (self.skill / "LICENSE").read_text()
        self.assertTrue(license_text.startswith("Required Notice: Copyright"))
        self.assertIn("PolyForm Noncommercial License 1.0.0", license_text)

    def test_no_bytecode_or_caches(self) -> None:
        names = zipfile.ZipFile(self.zip_path).namelist()
        self.assertFalse([n for n in names if "__pycache__" in n or n.endswith(".pyc")])

    def test_skill_frontmatter(self) -> None:
        text = (self.skill / "SKILL.md").read_text()
        match = re.match(r"---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(match)
        fields = dict(line.split(": ", 1) for line in match.group(1).splitlines())
        self.assertEqual(fields["name"], "personal-finance-agent")
        self.assertRegex(fields["name"], r"^[a-z0-9-]+$")
        self.assertLess(len(fields["description"]), 1024)

    def test_runs_standalone_with_sample_data(self) -> None:
        result = self._run("ask", "Compare August and September", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["response_status"], "verified")
        self.assertIn("(decrease)", payload["response"])
        self.assertIn(str(self.skill), payload["data"]["path"])

    def test_imports_pdf_statement_offline(self) -> None:
        result = self._run("import", str(self.skill / "data" / "sample" / "statement.pdf"), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["reconciled"])
        broken = self._run("import", str(self.skill / "data" / "sample" / "statement_broken.pdf"))
        self.assertEqual(broken.returncode, 3)
        self.assertIn("41.20 is probably missing", broken.stdout)

    def test_third_party_notice_bundled(self) -> None:
        notice = (self.skill / "THIRD_PARTY_NOTICES.md").read_text()
        self.assertIn("pypdf", notice)
        self.assertIn("BSD-3-Clause", notice)
        self.assertTrue((self.skill / "lib" / "pypdf" / "__init__.py").is_file())

    def test_runs_on_user_csv(self) -> None:
        csv_path = self.out / "mine.csv"
        csv_path.write_text(
            "transaction_id,date,description,merchant,amount,direction,category,currency\n"
            "R1,2026-11-03,Coffee,Bean Bar,4.50,expense,Dining,GBP\n"
            "R2,2026-11-09,Train,Rail Co,23.00,expense,Transport,GBP\n",
            encoding="utf-8",
        )
        result = self._run("ask", "How much did I spend in November?", "--csv", str(csv_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("GBP 27.50", result.stdout)


if __name__ == "__main__":
    unittest.main()
