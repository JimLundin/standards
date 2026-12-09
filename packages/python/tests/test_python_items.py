from typing import Final
lazy from pathlib import Path

from ordered.types import FrozenList
from standards_testkit.helpers import entry, gated
from standards_testkit.worktrees import tracked_project

TESTS: Final = """\
import pytest


class TestSizes:
    @pytest.mark.parametrize("size", list(map(int, "12")))
    def test_size(self, size: int) -> None:
        assert size
"""
NAMED: Final = (
    entry("tests/test_sizes.py", "list-map-filter")
    + 'names = ["TestSizes.test_size"]\n'
)


def test_a_decorator_s_finding_is_named_by_the_function_it_decorates(
    tmp_path: Path,
) -> None:
    project = tracked_project(
        tmp_path / "project",
        {"tests/test_sizes.py": TESTS, "exceptions.toml": NAMED},
    )
    (result,) = gated("python", project, "rules").units
    assert (
        FrozenList(
            f"{found.path}:{found.line}: {found.rule}"
            for found in result.findings
            if found.rule == "list-map-filter"
            or found.path == "exceptions.toml"
        )
        == FrozenList()
    )
