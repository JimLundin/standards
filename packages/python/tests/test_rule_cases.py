from pathlib import PurePosixPath
lazy from collections.abc import Callable, Mapping

import pytest
from checks.base import ast_grep
from checks.base.git_index import File, matching
from checks.base.sides import language_of, side_of
from checks.base.values import Outcome, required
from checks.gates.judging import read as read_file
from checks.gates.shared import STEP_FILES, declared_coverage, policy_judged
from checks.plan.suites import SUITES
from checks.rules.repository import markdown, policy, script_mode, workflows
from checks.rules.repository.script_mode import Modes
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.git import headed
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.cases import ran
from standards_testkit.helpers import STANDARDS, excepted
from standards_testkit.recorded import overlaid
lazy from standards_testkit.catalogued import Case

from standards_python.gates import python as gate
from standards_python.gates import unused
from standards_python.gates.sourced import PYPROJECT, Manifest
from standards_python.rules import (
    banned,
    immutability,
    purity,
    shell,
    structure,
)
from standards_python.rules.pyproject import Pyproject
from standards_python.rules.tool_output import (
    RuffFinding,
    lint_outcome,
    ruff_findings,
)
from standards_python.rules.vulture import pairs_tests
from tests.cases import CASES, EXAMPLE, SCANS

type Project = Mapping[str, str]
type Judge = Callable[[Case, Project], Outcome]

ROOT = "/project"


def python_files(project: Project, *sides: str) -> FrozenList[str]:
    return FrozenList(
        path
        for path in project
        if language_of(path) == "python" and side_of(path) in sides
    )


def files(project: Project) -> FrozenList[str]:
    return python_files(project, "sources", "tests")


def among(project: Project, paths: FrozenList[str]) -> Project:
    return FrozenOrderedDict(
        (path, text)
        for path in paths
        if (text := project.get(path)) is not None
    )


def declared(project: Project) -> Manifest:
    return optional(decode_toml, project.get(PYPROJECT), Pyproject)


def shelled(_: Case, project: Project) -> Outcome:
    sources = among(project, python_files(project, "sources"))
    return shell.run(declared(project), sources, excepted(project))


def immutable(_: Case, project: Project) -> Outcome:
    return immutability.run(among(project, files(project)), excepted(project))


def pure(_: Case, project: Project) -> Outcome:
    found = among(project, files(project))
    return purity.run(declared(project), found, excepted(project), ())


def structured(_: Case, project: Project) -> Outcome:
    return structure.run(among(project, files(project)), excepted(project))


def scanned(case: Case, project: Project) -> Outcome:
    report = "".join(
        found.output
        for name in SCANS
        if (found := case.recorded.get(name)) is not None
    )
    return banned.run(
        report,
        files(project),
        excepted(project),
        gate.known(ast_grep.wanted(report)),
    )


def swept(_: Case, project: Project) -> Outcome:
    paths = files(project)
    found = excepted(project)
    paired = pairs_tests("sources", found.entries, paths)
    reach = unused.Reach(
        FrozenList(),
        python_files(project, "sources") if paired else None,
        gate.loaded(declared(project), paths),
    )
    return unused.swept("sources", paths, reach, project, found)


def linted(case: Case, project: Project) -> Outcome:
    ruff = required(case.recorded, "ruff.json")
    found = ruff_findings(decode_json(ruff.output, list[RuffFinding]), ROOT)
    assert not excepted(project).entries
    return lint_outcome(found, ruff.status, Outcome())


def shared_text(project: Project, path: str) -> str | None:
    if PurePosixPath(path).is_absolute():
        return read_file("/", path)
    return project.get(path)


def policed(_: Case, project: Project) -> Outcome:
    asked = policy.Policy(
        gate.STANDARD_POLICY.configuration,
        STANDARDS.as_posix(),
        FrozenList(project),
    )
    found = FrozenOrderedDict(
        (path, text)
        for path in policy.paths(asked, excepted(project))
        if (text := shared_text(project, path)) is not None
    )
    return policy_judged(asked, gate.STANDARD_POLICY, gate.KINDS, found)


def executable(_: Case, project: Project) -> Outcome:
    index = FrozenList(File(path, "100644 blob") for path in project)
    shebangs = headed((path, text.encode()) for path, text in project.items())
    scripts = FrozenOrderedSet(shebangs)
    modes = Modes(index, scripts, index, scripts, shebangs)
    return script_mode.checked(modes, excepted(project))


def covered(_: Case, project: Project) -> Outcome:
    return declared_coverage(
        FrozenList(project), project.get(SUITES), excepted(project)
    )


def budgeted(_: Case, project: Project) -> Outcome:
    return markdown.budgeted(project)


def actionlinted(case: Case, project: Project) -> Outcome:
    report = required(case.recorded, "actionlint.jsonl").output
    steps = among(project, matching(FrozenList(project), STEP_FILES))
    return workflows.run(
        report,
        steps,
        excepted(project),
        schemas.known(schemas.KINDS, workflows.wanted(report, steps)),
    )


JUDGES = FrozenOrderedDict[str, Judge]({
    "exceptions": policed,
    "immutability": immutable,
    "lint": linted,
    "markdown": budgeted,
    "mode": executable,
    "parts": covered,
    "purity": pure,
    "shell": shelled,
    "rules": scanned,
    "structure": structured,
    "unused": swept,
    "workflows": actionlinted,
})


def judged(case: Case, project: Project) -> Outcome:
    return required(JUDGES, case.unit)(case, project)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_the_rule_finds_what_the_case_expects(case: Case) -> None:
    found = ran(case, overlaid(EXAMPLE, case.files, case.removed), judged)
    assert found == case.expected
