from typing import Final, NotRequired, TypedDict
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import JsonValue, Malformed, valid
from checks.base.values import Finding, Outcome, relative
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.markup import XmlElement

FAILURES: Final = FrozenOrderedSet(("failure", "error"))
REPORTED: Final = FrozenOrderedSet(("error", "warning"))
DIAGNOSTICS: Final = "generalDiagnostics"


class Location(TypedDict, extra_items=JsonValue):
    row: int


class RuffFinding(TypedDict, extra_items=JsonValue):
    code: str | None
    message: str
    filename: str
    location: Location | None


class Position(TypedDict, extra_items=JsonValue):
    line: int


class Span(TypedDict, extra_items=JsonValue):
    start: Position


class Diagnostic(TypedDict, extra_items=JsonValue):
    file: str
    severity: str
    message: str
    range: NotRequired[Span]
    rule: NotRequired[str]


def ruff_finding(root: str, *, found: RuffFinding) -> Finding:
    location = found.get("location")
    return Finding(
        rule=found.get("code") or "invalid-syntax",
        message=found.get("message"),
        path=relative(found.get("filename"), cwd=root),
        line=location.get("row") if location else None,
    )


def ruff_findings(
    report: Sequence[RuffFinding] | Malformed, *, root: str
) -> Result[FrozenList[Finding], Malformed]:
    match valid(report):
        case Ok(value=items):
            return Ok(
                value=FrozenList(
                    ruff_finding(root, found=item) for item in items
                )
            )
        case Err() as failure:
            return failure


def finding_line(finding: Finding) -> str:
    return f"{finding.path}:{finding.line}: {finding.rule} {finding.message}"


def reported(found: Sequence[Finding], *, status: int) -> Outcome:
    return Outcome(
        lines=FrozenList(map(finding_line, found)),
        status=status,
        findings=FrozenList(found),
    )


def lint_outcome(
    found: Sequence[Finding], *, status: int, stale: Outcome
) -> Outcome:
    return Outcome(
        lines=FrozenList((*map(finding_line, found), *stale.lines)),
        status=max(status, stale.status),
        findings=FrozenList((*found, *stale.findings)),
    )


def line_of(span: Span | None) -> int | None:
    if span is None:
        return None
    start = span.get("start")
    return start.get("line") + 1


def diagnosed(root: str, *, found: Diagnostic) -> Finding:
    return Finding(
        rule=found.get("rule") or "types",
        message=found.get("message"),
        path=relative(found.get("file"), cwd=root),
        line=line_of(found.get("range")),
    )


def diagnostics_of(
    report: Mapping[str, JsonValue] | Malformed,
) -> Result[JsonValue, Malformed]:
    match valid(report):
        case Ok(value=found):
            return Ok(value=found.get(DIAGNOSTICS))
        case Err() as failure:
            return failure


def type_findings(
    diagnostics: Sequence[Diagnostic] | Malformed, *, root: str
) -> Result[FrozenList[Finding], Malformed]:
    match valid(diagnostics):
        case Ok(value=items):
            return Ok(
                value=FrozenList(
                    diagnosed(root, found=item)
                    for item in items
                    if item.get("severity") in REPORTED
                )
            )
        case Err() as failure:
            return failure


def junit_cases(element: XmlElement) -> FrozenList[XmlElement]:
    return FrozenList((
        *((element,) if element.tag == "testcase" else ()),
        *(case for child in element.children for case in junit_cases(child)),
    ))


def failed_case(root: str, *, case: XmlElement, outcome: XmlElement) -> Finding:
    found = case.attributes
    test = "::".join(filter(None, (found.get("classname"), found.get("name"))))
    line = found.get("line")
    return Finding(
        rule=f"pytest:{outcome.tag}",
        message=f"{test}: {outcome.attributes.get('message', '')}",
        path=relative(file, cwd=root) if (file := found.get("file")) else None,
        line=int(line) + 1 if line and line.isdigit() else None,
    )


def failures(root: str, *, report: XmlElement) -> FrozenList[Finding]:
    return FrozenList(
        failed_case(root, case=case, outcome=outcome)
        for case in junit_cases(report)
        for outcome in case.children
        if outcome.tag in FAILURES
    )
