import re
from re import Match
from typing import Final, NotRequired, TypedDict
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import JsonValue, Malformed
from checks.base.values import Finding, Outcome, normalized
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok, Result

COMPILED: Final = re.compile(
    r"(?:(?P<path>.+)\((?P<line>\d+),\d+\): )?error (?P<rule>TS\d+): (?P<message>.*)"
)
KNIP_KINDS: Final = FrozenOrderedDict({
    "files": "unused file",
    "subpaths": "unused subpath",
    "dependencies": "unused dependency",
    "devDependencies": "unused devDependency",
    "optionalPeerDependencies": "referenced optional peerDependency",
    "unlisted": "unlisted dependency",
    "binaries": "unlisted binary",
    "unresolved": "unresolved import",
    "exports": "unused export",
    "nsExports": "export in a used namespace",
    "types": "unused exported type",
    "nsTypes": "exported type in a used namespace",
    "enumMembers": "unused exported enum member",
    "namespaceMembers": "unused exported namespace member",
    "duplicates": "duplicate export",
    "catalog": "unused catalog entry",
    "catalogReferences": "unresolved catalog reference",
    "cycles": "circular dependency",
})


class OxlintSpan(TypedDict, extra_items=JsonValue):
    line: int
    column: int


class OxlintLabel(TypedDict, extra_items=JsonValue):
    span: OxlintSpan


class OxlintDiagnostic(TypedDict, extra_items=JsonValue):
    message: str
    code: NotRequired[str]
    severity: str
    filename: str
    labels: NotRequired[Sequence[OxlintLabel]]


class OxlintReport(TypedDict, extra_items=JsonValue):
    diagnostics: Sequence[OxlintDiagnostic]


class KnipSymbol(TypedDict, extra_items=JsonValue):
    name: str
    namespace: NotRequired[str]
    line: NotRequired[int]


type KnipIssues = Sequence[KnipSymbol] | Sequence[Sequence[KnipSymbol]]


class KnipRow(TypedDict, extra_items=KnipIssues):
    file: str


class KnipJson(TypedDict, extra_items=JsonValue):
    issues: Sequence[KnipRow]


def line_number(found: Match[str]) -> int | None:
    return int(found["line"]) if found["line"] else None


def unformatted(paths: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            rule="oxfmt",
            message="not formatted as oxfmt formats it; fix: run oxfmt on it",
            path=normalized(path),
        )
        for path in paths
        if path
    )


def compiled(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            rule=found["rule"],
            message=found["message"],
            path=found["path"],
            line=line_number(found),
        )
        for line in lines
        if (found := COMPILED.fullmatch(line))
    )


def line_of(label: OxlintLabel) -> int:
    span = label.get("span")
    return span.get("line")


def oxlint_finding(diagnostic: OxlintDiagnostic) -> Finding:
    labels = diagnostic.get("labels", ())
    return Finding(
        rule=diagnostic.get("code") or "oxlint",
        message=diagnostic.get("message"),
        path=normalized(diagnostic.get("filename")),
        line=next((line_of(label) for label in labels), None),
    )


def oxlint_line(diagnostic: OxlintDiagnostic) -> str:
    spans = FrozenList(
        label.get("span") for label in diagnostic.get("labels", ())
    )
    place = next(
        (f":{span.get('line')}:{span.get('column')}" for span in spans), ""
    )
    severity = diagnostic.get("severity").capitalize()
    code = diagnostic.get("code") or "oxlint"
    return (
        f"{normalized(diagnostic.get('filename'))}{place}:"
        f" {diagnostic.get('message')} [{severity}/{code}]"
    )


def oxlint(
    report: Result[OxlintReport, Malformed], *, status: int
) -> Result[Outcome, Malformed]:
    if isinstance(report, Err):
        return report
    diagnostics = report.value.get("diagnostics")
    return Ok(
        value=Outcome(
            lines=FrozenList(oxlint_line(item) for item in diagnostics),
            status=status,
            findings=FrozenList(oxlint_finding(item) for item in diagnostics),
        )
    )


def knip_symbol(
    item: KnipSymbol | Sequence[KnipSymbol],
) -> FrozenList[KnipSymbol]:
    return FrozenList((item,) if isinstance(item, Mapping) else item)


def named(symbol: KnipSymbol) -> str:
    namespace = symbol.get("namespace")
    name = symbol.get("name")
    return f"{namespace}.{name}" if namespace else name


def symbol_groups(
    kind: str, *, items: str | KnipIssues
) -> FrozenList[FrozenList[KnipSymbol]]:
    if isinstance(items, str) or kind == "owners":
        return FrozenList()
    return FrozenList(group for group in map(knip_symbol, items) if group)


def knip_findings(row: KnipRow) -> FrozenList[Finding]:
    path = normalized(row.get("file"))
    return FrozenList(
        Finding(
            rule=f"knip/{kind}",
            message=f"{KNIP_KINDS.get(kind, kind)} `{', '.join(named(item) for item in group)}`",
            path=path,
            line=next(iter(group)).get("line"),
        )
        for kind, items in row.items()
        for group in symbol_groups(kind, items=items)
    )


def knip(
    report: Result[KnipJson, Malformed], *, status: int
) -> Result[Outcome, Malformed]:
    if isinstance(report, Err):
        return report
    rows = report.value.get("issues")
    return Ok(
        value=Outcome(
            status=status,
            findings=FrozenList(
                finding for row in rows for finding in knip_findings(row)
            ),
        )
    )


def joined(outcomes: Sequence[Outcome]) -> Outcome:
    return Outcome(
        lines=FrozenList(line for part in outcomes for line in part.lines),
        status=max((0, *(part.status for part in outcomes))),
        findings=FrozenList(
            finding for part in outcomes for finding in part.findings
        ),
    )
