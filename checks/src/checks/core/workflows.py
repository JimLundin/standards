import re
from dataclasses import dataclass
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.core.decoding import decode_json
from checks.core.exceptions import Exceptions, exceptions_in
from checks.core.stale import Finding, stale_issues
from checks.core.values import Inputs, Outcome, summarized

SHELLCHECK_CODE = re.compile(r"\bSC\d+\b")


@dataclass(frozen=True, slots=True)
class ActionlintError:
    message: str
    filepath: str
    line: int
    column: int
    kind: str


def error_of(line: str) -> ActionlintError:
    return decode_json(line, ActionlintError)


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


def uncovered(lines: Sequence[str], exceptions: Exceptions) -> FrozenList[str]:
    errors = FrozenList(map(error_of, lines))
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


def run(_: Sequence[str], inputs: Inputs) -> Outcome:
    return summarized(
        uncovered(
            FrozenList(line for line in inputs.stdin.splitlines() if line),
            exceptions_in(inputs),
        )
    )
