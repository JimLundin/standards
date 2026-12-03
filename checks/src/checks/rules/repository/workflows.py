import re
from dataclasses import dataclass
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.base.schema import Records, Schema, Wanted, accepted
from checks.base.stale import Finding, stale_issues
from checks.base.values import Outcome, summarized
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


def wanted(errors: str) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(ACTIONLINT_ERROR, line) for line in reported_lines(errors)
    )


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


def uncovered(
    lines: Sequence[str], exceptions: Exceptions, records: Records
) -> FrozenList[str]:
    errors = FrozenList(
        accepted(records, ACTIONLINT_ERROR, line) for line in lines
    )
    raw = FrozenList(
        Finding(error.filepath, rule_of(error)) for error in errors
    )
    stale = stale_issues(
        FrozenList(
            entry
            for entry in exceptions.entries
            if entry.rule.startswith("workflows/")
        ),
        raw,
    )
    return FrozenList(
        reported(error)
        for error in errors
        if not exceptions.covers(rule_of(error), error.filepath)
    ) + FrozenList(f"{issue.path}: {issue.message}" for issue in stale)


def run(errors: str, exceptions: Exceptions, records: Records) -> Outcome:
    return summarized(uncovered(reported_lines(errors), exceptions, records))
