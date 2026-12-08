lazy from collections.abc import Callable
lazy from pathlib import Path

from checks.runtime.git import git
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.catalogued import Found, Ran
from standards_testkit.worktrees import tracked, write
lazy from standards_testkit.catalogued import Case
lazy from standards_testkit.helpers import Gated

type Gate = Callable[[Path, str, str], Gated]


def lay(example: Path, case: Case, project: Path) -> None:
    listed = git(str(example), "ls-files").stdout.splitlines()
    write(
        project,
        FrozenOrderedDict(
            (path, (example / path).read_bytes().decode()) for path in listed
        ),
    )
    write(project, case.files)
    tracked(project)


def ran(case: Case, example: Path, project: Path, gate: Gate) -> Ran:
    lay(example, case, project)
    done = gate(project, case.tier, f"--checks={case.unit}")
    return Ran(
        done.outcome(case.unit),
        FrozenList(
            Found(finding.rule, finding.path, finding.line)
            for result in done.units
            if result.unit == case.unit
            for finding in result.findings
        ),
    )
