from dataclasses import dataclass
lazy from collections.abc import Sequence

from ordered import FrozenList

from checks.core.exceptions import Exceptions, exceptions_in
from checks.core.values import Inputs, Outcome, parse_json, summarized


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    column: int
    kind: str
    message: str

    @property
    def rule(self) -> str:
        return f"workflows/{self.kind}"


def finding_of(line: str) -> Finding:
    record = parse_json(line)
    return Finding(
        str(record.get("filepath")),
        int(str(record.get("line"))),
        int(str(record.get("column"))),
        str(record.get("kind")),
        str(record.get("message")),
    )


def reported(finding: Finding) -> str:
    return (
        f"{finding.path}:{finding.line}:{finding.column}: {finding.message}"
        f" [{finding.rule}]; fix: correct the workflow as actionlint says,"
        f" or, if it can't apply, a `{finding.rule}` exception with its reason"
    )


def uncovered(lines: Sequence[str], exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        reported(finding)
        for finding in map(finding_of, lines)
        if not exceptions.covers(finding.rule, finding.path)
    )


def run(_: Sequence[str], inputs: Inputs) -> Outcome:
    return summarized(
        uncovered(
            FrozenList(
                line
                for line in inputs.stdin.splitlines()
                if line.startswith("{")
            ),
            exceptions_in(inputs),
        )
    )
