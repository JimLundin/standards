from functools import partial
from typing import Final
lazy from pathlib import Path

import pytest
from checks.base.values import Failed, Passed, Verdict
from checks.gates.shared import policed, repository_units
from checks.plan.declaration import UnreadableError
from standards_runtime.collections import FrozenOrderedDict
from standards_testkit.gates import context, log
from standards_testkit.helpers import STANDARDS, entry
from standards_testkit.verdicts import ran
from standards_testkit.worktrees import repository, write
lazy from checks.plan.declaration import Context, Unit

from standards_python.gates import python as python_gate
from tests.texts import KINDS

PASSED: Final = "All checks passed\n"


PROBE: Final = "ab12"


TAG: Final = f"[DEBUG-{PROBE}]"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return repository(tmp_path)


def exceptions(given: Context) -> Unit:
    policy = partial(policed, standard=python_gate.STANDARD_POLICY, kinds=KINDS)
    first, *_ = repository_units(
        given,
        policy=policy,
        scan=partial(python_gate.scanned, files=()),
        rules=(),
    )
    return first


def test_exceptions_passes_a_project_that_keeps_the_policy(
    tmp_path: Path,
) -> None:
    given = context(STANDARDS / "python/runtime", logs=tmp_path)
    unit = exceptions(given)
    assert (unit.check, unit.scope) == ("exceptions", "project")
    assert (unit.tools, unit.version, unit.paths) == ((), None, ())
    assert ran(unit, given=given) == Verdict(status=Passed())
    assert log(given, check="exceptions") == PASSED


def test_exceptions_reads_the_sources_and_the_exceptions_of_the_project(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "app.py": f"VALUE = 1  # {TAG}\n",
            "exceptions.toml": entry("gone.py", rule="comment"),
        }),
    )
    given = context(root)
    assert isinstance(ran(exceptions(given), given=given).status, Failed)
    found = log(given, check="exceptions")
    assert "app.py:1: " in found
    assert "exceptions.toml (gone.py, comment)" in found


def test_exceptions_reports_a_file_it_cannot_decode(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"pyproject.toml": "[tool\n"}))
    given = context(root)
    assert ran(exceptions(given), given=given) == Verdict(status=Failed())
    (line,) = log(given, check="exceptions").splitlines()
    assert line.startswith("exceptions: ")


def test_exceptions_reports_a_source_that_is_not_utf8(root: Path) -> None:
    _ = (root / "app.py").write_bytes(b'VALUE = "\xe9"\n')
    given = context(root)
    with pytest.raises(UnreadableError, match=r"^app\.py is not UTF-8: "):
        _ = ran(exceptions(given), given=given)
