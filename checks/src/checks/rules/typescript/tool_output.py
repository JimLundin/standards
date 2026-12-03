import re
from typing import NotRequired, TypedDict
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.exceptions import EXCEPTIONS
from checks.base.schema import Malformed, valid
from checks.base.values import Finding, Outcome, normalized

UNFORMATTED = re.compile(r"(?P<path>\S.*) \(\d[^)]*\)")
LOCATED = re.compile(r"(?P<path>[^\s:].*?)(?::(?P<line>\d+))?: (?P<message>.+)")
STALE = re.compile(r"exceptions\.toml \((?P<entry>.+?)\): (?P<message>.*)")
COMPILED = re.compile(
    r"(?:(?P<path>.+)\((?P<line>\d+),\d+\): )?error (?P<rule>TS\d+): (?P<message>.*)"
)
KNIP_KINDS = FrozenOrderedDict({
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


class OxlintSpan(TypedDict):
    line: int
    column: int


class OxlintLabel(TypedDict):
    span: OxlintSpan


class OxlintDiagnostic(TypedDict):
    message: str
    code: NotRequired[str]
    severity: str
    filename: str
    labels: NotRequired[Sequence[OxlintLabel]]


class OxlintReport(TypedDict):
    diagnostics: Sequence[OxlintDiagnostic]


class KnipSymbol(TypedDict):
    name: str
    namespace: NotRequired[str]
    line: NotRequired[int]


type KnipIssues = Sequence[KnipSymbol] | Sequence[Sequence[KnipSymbol]]


class KnipRow(TypedDict, extra_items=KnipIssues):
    file: str


class KnipJson(TypedDict):
    issues: Sequence[KnipRow]


def line_number(found: re.Match[str]) -> int | None:
    return int(found["line"]) if found["line"] else None


def unformatted(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            "oxfmt",
            "not formatted as oxfmt formats it; fix: run oxfmt on it",
            found["path"],
        )
        for line in lines
        if (found := UNFORMATTED.fullmatch(line))
    )


def compiled(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            found["rule"], found["message"], found["path"], line_number(found)
        )
        for line in lines
        if (found := COMPILED.fullmatch(line))
    )


def stale_findings(lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            "stale-exception",
            f"({found['entry']}) {found['message']}",
            EXCEPTIONS,
        )
        for line in lines
        if (found := STALE.fullmatch(line))
    )


def measure_findings(check: str, lines: Sequence[str]) -> FrozenList[Finding]:
    return FrozenList(
        Finding(check, found["message"], found["path"], line_number(found))
        for line in lines
        if not STALE.fullmatch(line) and (found := LOCATED.fullmatch(line))
    )


def line_of(label: OxlintLabel) -> int:
    span = label.get("span")
    return span.get("line")


def oxlint_finding(diagnostic: OxlintDiagnostic) -> Finding:
    labels = diagnostic.get("labels", ())
    return Finding(
        diagnostic.get("code") or "oxlint",
        diagnostic.get("message"),
        normalized(diagnostic.get("filename")),
        next((line_of(label) for label in labels), None),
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


def oxlint(report: OxlintReport | Malformed, status: int) -> Outcome:
    diagnostics = valid(report).get("diagnostics")
    return Outcome(
        FrozenList(oxlint_line(item) for item in diagnostics),
        status,
        findings=FrozenList(oxlint_finding(item) for item in diagnostics),
    )


def knip_symbol(
    item: KnipSymbol | Sequence[KnipSymbol],
) -> FrozenList[KnipSymbol]:
    return FrozenList((item,) if isinstance(item, dict) else item)


def named(symbol: KnipSymbol) -> str:
    namespace = symbol.get("namespace")
    name = symbol.get("name")
    return f"{namespace}.{name}" if namespace else name


def knip_findings(row: KnipRow) -> FrozenList[Finding]:
    path = normalized(row.get("file"))
    return FrozenList(
        Finding(
            f"knip/{kind}",
            f"{KNIP_KINDS.get(kind, kind)} `{', '.join(named(item) for item in group)}`",
            path,
            next(iter(group)).get("line"),
        )
        for kind, items in row.items()
        if not isinstance(items, str) and kind != "owners"
        for group in map(knip_symbol, items)
        if group
    )


def knip(report: KnipJson | Malformed) -> FrozenList[Finding]:
    rows = valid(report).get("issues")
    return FrozenList(finding for row in rows for finding in knip_findings(row))
