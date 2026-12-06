import sys
lazy from pathlib import Path

from checks.runtime.process import run
from ordered.types import FrozenList
from standards_testkit.helpers import STANDARDS, decode_json

from standards_python.rules.drift import PYTHON_STANDARD
from standards_python.rules.tool_output import RuffFinding

CONFIG = STANDARDS / PYTHON_STANDARD
UNITTEST = """\
import unittest


class TestTotal(unittest.TestCase):
    def test_total(self) -> None:
        total = sum((1, 1))
        self.assertTrue(total == 2)
"""
PYTEST = """\
def test_total() -> None:
    total = sum((1, 1))
    assert total == 2
"""


def ruff_codes(folder: Path, text: str) -> FrozenList[str | None]:
    path = folder / "test_total.py"
    _ = path.write_text(text, encoding="utf-8")
    done = run(
        sys.executable,
        "-m",
        "ruff",
        "check",
        "--no-cache",
        "--config",
        str(CONFIG),
        "--output-format",
        "json",
        str(path),
    )
    found = decode_json(done.stdout, list[RuffFinding])
    return FrozenList(finding.get("code") for finding in found)


def test_the_standard_ruff_config_rejects_a_unittest_boolean_assertion(
    tmp_path: Path,
) -> None:
    assert "PT009" in ruff_codes(tmp_path, UNITTEST)


def test_a_plain_assert_that_pytest_rewrites_passes_pt009(
    tmp_path: Path,
) -> None:
    assert "PT009" not in ruff_codes(tmp_path, PYTEST)
