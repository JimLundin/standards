from functools import partial
lazy from pathlib import Path

import pytest
from standards_testkit.cases import ran
from standards_testkit.helpers import STANDARDS, gated
from standards_testkit.worktrees import repository
lazy from standards_testkit.catalogued import Case

from tests.cases import CASES

EXAMPLE = STANDARDS / "python/examples/tally"


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_the_unit_finds_what_the_case_expects(
    case: Case, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = repository(tmp_path, monkeypatch)
    found = ran(case, EXAMPLE, project, partial(gated, "python"))
    assert found == case.expected
