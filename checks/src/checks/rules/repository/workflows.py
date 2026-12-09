from dataclasses import dataclass, replace
from re import compile as regex
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.ordered import FrozenList, FrozenOrderedDict

from checks.base.schema import Records, Schema, Wanted, accepted, decoded
from checks.base.stale import Finding, issue_line, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, summarized
from checks.rules.repository import run_steps, verify_only
from checks.rules.repository.run_steps import STEP_FILE
from checks.rules.repository.verify_only import StepFinding
lazy from checks.base.exceptions import Exceptions, Issue

SHELLCHECK_CODE: Final = regex(r"\bSC\d+\b")


@final
@dataclass(frozen=True, slots=True)
class ActionlintError:
    message: str
    filepath: str
    line: int
    column: int
    kind: str


def actionlint_failed(status: int, *, errors: str) -> bool:
    return status > 1 or (status == 1 and not errors)


ACTIONLINT_ERROR: Final[Schema[ActionlintError]] = Schema("ActionlintError")


def reported_lines(errors: str) -> FrozenList[str]:
    return FrozenList(line for line in errors.splitlines() if line)


def wanted(errors: str, *, files: Mapping[str, str]) -> FrozenList[Wanted]:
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
    files: Mapping[str, str], *, records: Records
) -> FrozenList[StepFinding]:
    parsed = FrozenOrderedDict(
        (path, decoded(records, schema=STEP_FILE, source=text))
        for path, text in files.items()
    )
    return FrozenList((
        *(
            StepFinding(run_steps.RULE, path, found)
            for path, file in parsed.items()
            for found in run_steps.findings(path, file=file)
        ),
        *verify_only.findings(parsed),
    ))


def stale(
    exceptions: Exceptions,
    *,
    errors: Sequence[ActionlintError],
    steps: Sequence[StepFinding],
) -> FrozenList[Issue]:
    return stale_exceptions(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule.startswith("workflows/")
        ),
        found=FrozenList((
            *(Finding(error.filepath, rule_of(error)) for error in errors),
            *(Finding(step.path, step.rule) for step in steps),
        )),
    )


def run(
    errors: str,
    *,
    files: Mapping[str, str],
    exceptions: Exceptions,
    records: Records,
) -> Outcome:
    parsed = FrozenList(
        accepted(records, schema=ACTIONLINT_ERROR, source=line)
        for line in reported_lines(errors)
    )
    steps = step_findings(files, records=records)
    kept = FrozenList(
        error
        for error in parsed
        if not exceptions.covers(rule_of(error), path=error.filepath)
    )
    unexcepted = FrozenList(
        step
        for step in steps
        if not exceptions.covers(step.rule, path=step.path)
    )
    lines = FrozenList((
        *map(reported, kept),
        *(step.line for step in unexcepted),
        *map(issue_line, stale(exceptions, errors=parsed, steps=steps)),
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
                Reported(
                    step.rule,
                    step.line.removeprefix(f"{step.path}: "),
                    step.path,
                )
                for step in unexcepted
            ),
        )),
    )
