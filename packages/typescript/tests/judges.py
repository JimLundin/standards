from pathlib import PurePosixPath
from typing import Final
lazy from collections.abc import Callable, Mapping

from checks.base import ast_grep
from checks.base.exceptions import UNUSED
from checks.base.git_index import matching
from checks.base.package_json import PackageManifest
from checks.base.schema import InvalidInputError
from checks.base.values import Outcome, required
from checks.gates.judging import read as read_file
from checks.gates.shared import policy_judged
from checks.rules.repository import policy
from checks.runtime import schemas
from checks.runtime.decoder import decode_json
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import STANDARDS, excepted
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records
lazy from standards_testkit.catalogued import Case, Recorded

from standards_typescript.gates import typescript as gate
from standards_typescript.rules import (
    knip,
    tool_output,
    typescript_api,
    typescript_measure,
    typescript_stale,
    unused_members,
)
from standards_typescript.rules import shell as typescript_shell
from standards_typescript.rules.drift import oxlint_validate
from standards_typescript.rules.typescript_config import OxlintInspection
from standards_typescript.rules.typescript_entry import run as entry_run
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
type Measure = Callable[[str, Exceptions, Records], Outcome]

MEASURES: Final = FrozenOrderedDict[str, Measure]({
    "api": typescript_api.run,
    "shell": typescript_shell.typescript_run,
    "shell-share": typescript_shell.typescript_share_run,
    "unused-members": unused_members.run,
})
INSPECTION: Final = "oxlint.inspection.json"
RESOLVED: Final = FrozenOrderedDict({
    gate.OXLINT: "oxlint.project.json",
    f"{gate.OXLINT}#inspection": INSPECTION,
    f"{gate.STANDARD}/{gate.OXLINT}": "oxlint.standard.json",
})


def scripts(project: Project) -> FrozenList[str]:
    return matching(FrozenList(project), gate.SCRIPTS)


def output(case: Case, name: str) -> Recorded:
    return required(case.recorded, name)


def text(case: Case, name: str) -> str:
    found = case.recorded.get(name)
    return found.output if found else ""


def measures(case: Case, project: Project) -> Outcome:
    records = output(case, gate.MEASURE).output
    judge = required(MEASURES, case.unit)
    return judge(
        records,
        excepted(project),
        gate.known(typescript_measure.wanted(records)),
    )


def entered(case: Case, project: Project) -> Outcome:
    records = output(case, gate.MEASURE).output
    manifests = FrozenOrderedDict(
        (path, decode_json(found, PackageManifest))
        for path, found in project.items()
        if PurePosixPath(path).name == gate.MANIFEST
    )
    return entry_run(
        records, manifests, gate.known(typescript_measure.wanted(records))
    )


def audit(case: Case, report: str, scope: str) -> Audit:
    return Audit(decode_json(text(case, report), LintReport), text(case, scope))


def lint_audit(case: Case, project: Project) -> Outcome:
    exceptions = excepted(project)
    if not typescript_stale.globs("lint", exceptions):
        return Outcome()
    imported = "oxlint-audit-imports.json" in case.recorded
    rules = case.recorded.get("oxlint-rules.json")
    found = LintAudit(
        audit(case, "oxlint-audit.json", "oxlint-audit-files"),
        audit(case, "oxlint-audit-imports.json", "oxlint-audit-import-files")
        if imported
        else None,
        decode_json(rules.output, list[LintRule]) if rules else None,
    )
    return typescript_stale.lint(found, scripts(project), exceptions)


def linted(case: Case, project: Project) -> Outcome:
    reports = FrozenList(
        gate.oxlint_outcome(found.output, found.status)
        for name in ("oxlint.json", "oxlint-imports.json")
        if (found := case.recorded.get(name)) is not None
    )
    return gate.joined_outcomes((*reports, lint_audit(case, project)))


def unused(case: Case, _: Project) -> Outcome:
    found = output(case, "knip.json")
    return gate.knip_outcome(found.output, found.status)


def knip_audit(case: Case, project: Project) -> Outcome:
    exceptions = excepted(project)
    if not typescript_stale.globs(UNUSED, exceptions):
        return Outcome()
    return typescript_stale.knip(
        FrozenList(
            decode_json(text(case, name), KnipReport)
            for name in ("knip-audit.json", "knip-tests-audit.json")
        ),
        exceptions,
    )


def unused_tests(case: Case, project: Project) -> Outcome:
    found = output(case, "knip-tests.json")
    hints = decode_json(
        text(case, "knip-tests.hints.json"), list[knip.KnipHint]
    )
    return gate.joined_outcomes((
        gate.knip_outcome(found.output, found.status),
        knip.stale(hints, excepted(project)),
        knip_audit(case, project),
    ))


def scanned(case: Case, project: Project) -> Outcome:
    report = "".join(
        found.output
        for name in SCANS
        if (found := case.recorded.get(name)) is not None
    )
    return ast_grep.run(
        ast_grep.Scanned(report, scripts(project)),
        excepted(project),
        schemas.known(schemas.KINDS, ast_grep.wanted(report)),
    )


def formatted(case: Case, _: Project) -> Outcome:
    found = output(case, "oxfmt.txt")
    lines = FrozenList(found.output.splitlines())
    findings = tool_output.unformatted(lines)
    return Outcome(lines, found.status, findings=findings)


def typed(case: Case, _: Project) -> Outcome:
    found = output(case, "effect-tsgo.txt")
    lines = FrozenList(found.output.splitlines())
    findings = tool_output.compiled(lines)
    return Outcome(lines, found.status, findings=findings)


def shared_text(case: Case, project: Project, path: str) -> str | None:
    if path in RESOLVED.values():
        return text(case, path)
    if PurePosixPath(path).is_absolute():
        return read_file("/", path)
    return project.get(path)


def validated(case: Case, project: Project) -> Outcome:
    inspection = decode_json(text(case, INSPECTION), OxlintInspection)
    try:
        return oxlint_validate(inspection, excepted(project))
    except InvalidInputError as error:
        return Outcome(FrozenList((f"exceptions: {error}",)), 1)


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
    return Outcome(shown + found.lines, 1, findings=found.findings)


def policed(case: Case, project: Project) -> Outcome:
    configured = gate.OXLINT in project
    failed = rejected(case, project) if configured else None
    if failed is not None:
        return failed
    asked = policy.Policy(
        gate.STANDARD_POLICY.configuration,
        STANDARDS.as_posix(),
        FrozenList(project),
        RESOLVED if configured else FrozenOrderedDict(),
    )
    found = FrozenOrderedDict(
        (path, found)
        for path in policy.paths(asked, excepted(project))
        if (found := shared_text(case, project, path)) is not None
    )
    return policy_judged(asked, gate.STANDARD_POLICY, gate.KINDS, found)


JUDGES: Final = FrozenOrderedDict[str, Judge]({
    "api": measures,
    "entry": entered,
    "exceptions": policed,
    "format": formatted,
    "lint": linted,
    "shell": measures,
    "shell-share": measures,
    "rules": scanned,
    "types": typed,
    "unused": unused,
    "unused-members": measures,
    "unused-tests": unused_tests,
})


def judged(case: Case, project: Project) -> Outcome:
    return required(JUDGES, case.unit)(case, project)
