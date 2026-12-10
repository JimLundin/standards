from dataclasses import replace
from functools import partial
from typing import Final
lazy from pathlib import Path

import pytest
from checks.base.values import Failed, Passed, Verdict
from checks.gates.shared import policed, repository_units, scanned
from standards_runtime.collections import FrozenOrderedDict
from standards_testkit.fixes import assert_names_the_fix
from standards_testkit.gates import context, log
from standards_testkit.helpers import NO_REPOSITORY
from standards_testkit.verdicts import ran
from standards_testkit.worktrees import repository, tracked, write
lazy from checks.plan.declaration import Context, Unit

from standards_rust.gates import rust as rust_gate
from tests.texts import KINDS

PASSED: Final = "All checks passed\n"


PROBE: Final = "ab12"


TAG: Final = f"[DEBUG-{PROBE}]"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return repository(tmp_path)


def exceptions(given: Context) -> Unit:
    policy = partial(policed, standard=rust_gate.STANDARD_POLICY, kinds=KINDS)
    first, *_ = repository_units(
        given,
        policy=policy,
        scan=partial(scanned, scans=rust_gate.rule_scans),
        rules=(),
    )
    return first


def test_exceptions_reports_a_tracked_file_git_ignores(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({"part/kept.log": "", "other/kept.log": ""}),
    )
    tracked(root)
    write(root, files=FrozenOrderedDict({".gitignore": "*.log\n"}))
    given = context(root / "part")
    assert ran(exceptions(given), given=given) == Verdict(status=Failed())
    finding, summary = log(given, check="exceptions").splitlines()
    assert finding.startswith("kept.log: git ignores this tracked file")
    assert_names_the_fix(finding)
    assert summary == "Found 1 issues"


def test_exceptions_runs_out_of_git(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    write(
        tmp_path / "work",
        files=FrozenOrderedDict({"app.rs": f"const VALUE: u8 = 1; // {TAG}\n"}),
    )
    given = replace(context(tmp_path / "work"), snapshot=NO_REPOSITORY)
    assert ran(exceptions(given), given=given) == Verdict(status=Passed())
    assert log(given, check="exceptions") == PASSED
