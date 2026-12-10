from pathlib import PurePosixPath
from typing import Final
lazy from collections.abc import Callable, Mapping

from checks.base import ast_grep
from checks.base.exceptions import UNUSED
from checks.base.git_index import matching
from checks.base.schema import InvalidInputError
from checks.base.values import Outcome
from checks.gates.judging import read as read_file
from checks.gates.shared import policy_judged
from checks.rules.repository import policy
from checks.runtime import schemas
from checks.runtime.decoder import decode_json
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import STANDARDS, excepted
lazy from standards_testkit.catalogued import Case, Recorded

from standards_typescript.gates import typescript as gate
from standards_typescript.rules import knip, tool_output, typescript_stale
from standards_typescript.rules.drift import oxlint_validate
from standards_typescript.rules.typescript_config import OxlintInspection
from standards_typescript.rules.typescript_stale import (
    Audit,
    KnipReport,
    LintAudit,
    LintReport,
    LintRule,
)
from tests.cases import SCANS

type Project = Mapping[str, str]
type Judge = Callable[[Case, Project], Outcome]

INSPECTION: Final = "oxlint.inspection.json"
RESOLVED: Final = FrozenOrderedDict({
    gate.OXLINT: "oxlint.project.json",
    f"{gate.OXLINT}#inspection": INSPECTION,
    f"{gate.STANDARD}/{gate.OXLINT}": "oxlint.standard.json",
})


def scripts(project: Project) -> FrozenList[str]:
    return matching(FrozenList(project), globs=gate.SCRIPTS)


def output(case: Case, name: str) -> Recorded:
    found = case.recorded.get(name)
    assert found is not None
    return found


def text(case: Case, name: str) -> str:
    found = case.recorded.get(name)
    return found.output if found else ""


def audit(case: Case, report: str, scope: str) -> Audit:
    return Audit(
        report=decode_json(text(case, report), schema=LintReport),
        scope=text(case, scope),
    )


def lint_audit(case: Case, project: Project) -> Outcome:
    exceptions = excepted(project)
    if not typescript_stale.globs("lint", exceptions=exceptions):
        return Outcome()
    imported = "oxlint-audit-imports.json" in case.recorded
    rules = case.recorded.get("oxlint-rules.json")
    found = LintAudit(
        main=audit(case, "oxlint-audit.json", "oxlint-audit-files"),
        imports=audit(
            case, "oxlint-audit-imports.json", "oxlint-audit-import-files"
        )
        if imported
        else None,
        untyped_rules=decode_json(rules.output, schema=list[LintRule])
        if rules
        else None,
    )
    return typescript_stale.lint(
        found, files=scripts(project), exceptions=exceptions
    )


def linted(case: Case, project: Project) -> Outcome:
    reports = FrozenList(
        gate.oxlint_outcome(found.output, status=found.status)
        for name in ("oxlint.json", "oxlint-imports.json")
        if (found := case.recorded.get(name)) is not None
    )
    return gate.joined_outcomes((*reports, lint_audit(case, project)))


def unused(case: Case, _: Project) -> Outcome:
    found = output(case, "knip.json")
    return gate.knip_outcome(found.output, status=found.status)


def knip_audit(case: Case, project: Project) -> Outcome:
    exceptions = excepted(project)
    if not typescript_stale.globs(UNUSED, exceptions=exceptions):
        return Outcome()
    return typescript_stale.knip(
        FrozenList(
            decode_json(text(case, name), schema=KnipReport)
            for name in ("knip-audit.json", "knip-tests-audit.json")
        ),
        exceptions=exceptions,
    )


def unused_tests(case: Case, project: Project) -> Outcome:
    found = output(case, "knip-tests.json")
    hints = decode_json(
        text(case, "knip-tests.hints.json"), schema=list[knip.KnipHint]
    )
    return gate.joined_outcomes((
        gate.knip_outcome(found.output, status=found.status),
        knip.stale(hints, exceptions=excepted(project)),
        knip_audit(case, project),
    ))


def scanned(case: Case, project: Project) -> Outcome:
    report = "".join(
        found.output
        for name in SCANS
        if (found := case.recorded.get(name)) is not None
    )
    return ast_grep.run(
        ast_grep.Scanned(report=report, files=scripts(project)),
        exceptions=excepted(project),
        records=schemas.known(schemas.KINDS, wanted=ast_grep.wanted(report)),
    )


def formatted(case: Case, _: Project) -> Outcome:
    found = output(case, "oxfmt.txt")
    lines = FrozenList(found.output.splitlines())
    findings = tool_output.unformatted(lines)
    return Outcome(lines=lines, status=found.status, findings=findings)


def typed(case: Case, _: Project) -> Outcome:
    found = output(case, "effect-tsgo.txt")
    lines = FrozenList(found.output.splitlines())
    findings = tool_output.compiled(lines)
    return Outcome(lines=lines, status=found.status, findings=findings)


def shared_text(case: Case, project: Project, path: str) -> str | None:
    if path in RESOLVED.values():
        return text(case, path)
    if PurePosixPath(path).is_absolute():
        return read_file("/", path=path)
    return project.get(path)


def validated(case: Case, project: Project) -> Outcome:
    inspection = decode_json(text(case, INSPECTION), schema=OxlintInspection)
    try:
        return oxlint_validate(inspection, exceptions=excepted(project))
    except InvalidInputError as error:
        return Outcome(lines=FrozenList((f"exceptions: {error}",)), status=1)


def rejected(case: Case, project: Project) -> Outcome | None:
    printed = FrozenList(
        case.recorded.get(name)
        for name in RESOLVED.values()
        if name != INSPECTION
    )
    failed = next(
        (found for found in printed if found is None or found.status), None
    )
    if failed is None and all(printed):
        return None
    found = validated(case, project)
    shown = FrozenList(failed.output.splitlines()) if failed else FrozenList()
    return Outcome(lines=shown + found.lines, status=1, findings=found.findings)


def policed(case: Case, project: Project) -> Outcome:
    configured = gate.OXLINT in project
    failed = rejected(case, project) if configured else None
    if failed is not None:
        return failed
    asked = policy.Policy(
        configuration=gate.STANDARD_POLICY.configuration,
        standards=STANDARDS.as_posix(),
        files=FrozenList(project),
        resolved=RESOLVED if configured else FrozenOrderedDict(),
    )
    found = FrozenOrderedDict(
        (path, found)
        for path in policy.paths(asked, exceptions=excepted(project))
        if (found := shared_text(case, project, path)) is not None
    )
    return policy_judged(
        asked, standard=gate.STANDARD_POLICY, kinds=gate.KINDS, found=found
    )


JUDGES: Final = FrozenOrderedDict[str, Judge]({
    "exceptions": policed,
    "format": formatted,
    "lint": linted,
    "rules": scanned,
    "types": typed,
    "unused": unused,
    "unused-tests": unused_tests,
})


def judged(case: Case, project: Project) -> Outcome:
    judge = JUDGES.get(case.unit)
    assert judge is not None
    return judge(case, project)
