import re
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.base.schema import Records, Schema, Wanted, accepted, decoded
from checks.base.stale import Finding, stale_issues
from checks.base.values import Outcome, summarized
from checks.rules.repository import run_steps
from checks.rules.repository.run_steps import STEP_FILE
lazy from checks.base.exceptions import Exceptions

SHELLCHECK_CODE = re.compile(r"\bSC\d+\b")


@dataclass(frozen=True, slots=True)
class ActionlintError:
    message: str
    filepath: str
    line: int
    column: int
    kind: str


def actionlint_failed(status: int, errors: str) -> bool:
    return status > 1 or (status == 1 and not errors)


ACTIONLINT_ERROR: Schema[ActionlintError] = Schema("ActionlintError")


def reported_lines(errors: str) -> FrozenList[str]:
    return FrozenList(line for line in errors.splitlines() if line)


def wanted(errors: str, files: Mapping[str, str]) -> FrozenList[Wanted]:
    return FrozenList((
        *(Wanted(ACTIONLINT_ERROR, line) for line in reported_lines(errors)),
        *(Wanted(STEP_FILE, text) for text in files.values()),
    ))


def rule_of(error: ActionlintError) -> str:
    code = SHELLCHECK_CODE.search(error.message)
    if error.kind == "shellcheck" and code:
        return f"workflows/shellcheck/{code[0]}"
    return f"workflows/{error.kind}"


def reported(error: ActionlintError) -> str:
    rule = rule_of(error)
    filepath = error.filepath
    return (
        f"{filepath}:{error.line}:{error.column}:"
        f" {error.message} [{rule}]; fix: correct the workflow as"
        f" actionlint says, or, if it can't apply, a `{rule}` exception with"
        " its reason"
    )


def step_findings(
    files: Mapping[str, str], records: Records
) -> FrozenList[tuple[str, str]]:
    return FrozenList(
        (path, found)
        for path, text in files.items()
        for found in run_steps.findings(path, decoded(records, STEP_FILE, text))
    )


def uncovered(
    lines: Sequence[str],
    files: Mapping[str, str],
    exceptions: Exceptions,
    records: Records,
) -> FrozenList[str]:
    errors = FrozenList(
        accepted(records, ACTIONLINT_ERROR, line) for line in lines
    )
    steps = step_findings(files, records)
    raw = FrozenList((
        *(Finding(error.filepath, rule_of(error)) for error in errors),
        *(Finding(path, run_steps.RULE) for path, _ in steps),
    ))
    stale = stale_issues(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule.startswith("workflows/")
        ),
        raw,
    )
    return FrozenList((
        *(
            reported(error)
            for error in errors
            if not exceptions.covers(rule_of(error), error.filepath)
        ),
        *(
            found
            for path, found in steps
            if not exceptions.covers(run_steps.RULE, path)
        ),
        *(f"{issue.path}: {issue.message}" for issue in stale),
    ))


def run(
    errors: str,
    files: Mapping[str, str],
    exceptions: Exceptions,
    records: Records,
) -> Outcome:
    return summarized(
        uncovered(reported_lines(errors), files, exceptions, records)
    )
