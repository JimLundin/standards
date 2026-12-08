from fnmatch import fnmatchcase
lazy from collections.abc import Callable, Mapping

import pytest
from checks.base import ast_grep
from checks.base.values import Outcome, required
from checks.runtime import schemas
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import laid, ran
from standards_testkit.helpers import STANDARDS, excepted
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records
lazy from standards_testkit.catalogued import Case

from standards_typescript.gates.typescript import (
    SCRIPTS,
    joined_outcomes,
    knip_outcome,
    known,
    oxlint_outcome,
)
from standards_typescript.rules import shell as typescript_shell
from standards_typescript.rules import (
    typescript_api,
    typescript_measure,
    typescript_stale,
    unused_members,
)
from tests.cases import CASES

type Project = Mapping[str, str]
type Judge = Callable[[Case, Project], Outcome]
type Measure = Callable[[str, Exceptions, Records], Outcome]

EXAMPLE = STANDARDS / "packages/typescript/config/fixtures/compliant"
MEASURES = FrozenOrderedDict[str, Measure]({
    "api": typescript_api.run,
    "shell": typescript_shell.typescript_run,
    "unused-members": unused_members.run,
})


def measures(case: Case, project: Project) -> Outcome:
    records = required(case.recorded, "typescript-measure").output
    judge = required(MEASURES, case.unit)
    return judge(
        records, excepted(project), known(typescript_measure.wanted(records))
    )


def linted(case: Case, project: Project) -> Outcome:
    assert not typescript_stale.globs("lint", excepted(project))
    return joined_outcomes(
        FrozenList(
            oxlint_outcome(found.output, found.status)
            for name in ("oxlint", "oxlint-imports")
            for found in (required(case.recorded, name),)
        )
    )


def unused(case: Case, _: Project) -> Outcome:
    found = required(case.recorded, "knip")
    return knip_outcome(found.output, found.status)


def scanned(case: Case, project: Project) -> Outcome:
    report = required(case.recorded, "ast-grep").output
    scripts = FrozenList(
        path
        for path in project
        if any(fnmatchcase(path, glob) for glob in SCRIPTS)
    )
    return ast_grep.run(
        ast_grep.Scanned(report, scripts),
        excepted(project),
        schemas.known(schemas.KINDS, ast_grep.wanted(report)),
    )


JUDGES = FrozenOrderedDict[str, Judge]({
    "api": measures,
    "lint": linted,
    "shell": measures,
    "slop": scanned,
    "unused": unused,
    "unused-members": measures,
})


def judged(case: Case, project: Project) -> Outcome:
    return required(JUDGES, case.unit)(case, project)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_the_rule_finds_what_the_case_expects(case: Case) -> None:
    found = ran(case, laid(EXAMPLE, case), judged)
    assert found == case.expected
