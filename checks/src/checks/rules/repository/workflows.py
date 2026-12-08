import re
from dataclasses import dataclass, replace
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.base.schema import Records, Schema, Wanted, accepted, decoded
from checks.base.stale import Finding, issue_line, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, summarized
from checks.rules.repository import run_steps
from checks.rules.repository.run_steps import STEP_FILE
lazy from checks.base.exceptions import Exceptions, Issue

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


def stale(
    exceptions: Exceptions,
    errors: Sequence[ActionlintError],
    steps: Sequence[tuple[str, str]],
) -> FrozenList[Issue]:
    return stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule.startswith("workflows/")
        ),
        FrozenList((
            *(Finding(error.filepath, rule_of(error)) for error in errors),
            *(Finding(path, run_steps.RULE) for path, _ in steps),
        )),
    )


def run(
    errors: str,
    files: Mapping[str, str],
    exceptions: Exceptions,
    records: Records,
) -> Outcome:
    parsed = FrozenList(
        accepted(records, ACTIONLINT_ERROR, line)
        for line in reported_lines(errors)
    )
    steps = step_findings(files, records)
    kept = FrozenList(
        error
        for error in parsed
        if not exceptions.covers(rule_of(error), error.filepath)
    )
    unexcepted = FrozenList(
        (path, found)
        for path, found in steps
        if not exceptions.covers(run_steps.RULE, path)
    )
    lines = FrozenList((
        *map(reported, kept),
        *(found for _, found in unexcepted),
        *map(issue_line, stale(exceptions, parsed, steps)),
    ))
    return replace(
        summarized(lines),
        findings=FrozenList((
            *(
                Reported(
                    rule_of(error), error.message, error.filepath, error.line
                )
                for error in kept
            ),
            *(
                Reported(run_steps.RULE, found.removeprefix(f"{path}: "), path)
                for path, found in unexcepted
            ),
        )),
    )
