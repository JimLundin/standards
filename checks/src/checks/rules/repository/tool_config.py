import ast
import json
from dataclasses import dataclass, replace
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import (
    EXCEPTIONS,
    FLAKY,
    UNUSED,
    ExceptionEntry,
    Exceptions,
    mixed_unused,
    named,
)
from checks.base.sides import collected, side_of
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, listing, matches, posix, required, text
lazy from checks.base.sides import Side

PYTEST_HOOKS = FrozenOrderedDict({
    "function": FrozenOrderedSet((
        "setup_module",
        "teardown_module",
        "setup_function",
        "teardown_function",
    )),
    "method": FrozenOrderedSet((
        "setup_class",
        "teardown_class",
        "setup_method",
        "teardown_method",
    )),
})


@dataclass(frozen=True, slots=True)
class Scope:
    name: str
    start: int
    header: int
    end: int


def scopes(text: str) -> FrozenList[Scope]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return FrozenList()
    return FrozenList(
        Scope(
            node.name,
            min(
                (decorator.lineno for decorator in node.decorator_list),
                default=node.lineno,
            ),
            node.lineno,
            node.end_lineno or node.lineno,
        )
        for node in ast.walk(tree)
        if isinstance(
            node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        )
    )


def qualified(found: Sequence[Scope], line: int, name: str) -> str:
    enclosing = sorted(
        (
            scope
            for scope in found
            if scope.start <= line <= scope.end
            and not (scope.name == name and line <= scope.header)
        ),
        key=lambda scope: scope.start,
    )
    return ".".join((*(scope.name for scope in enclosing), name))


@dataclass(frozen=True, slots=True)
class Finding:
    line: str
    file: str
    kind: str
    item: str
    number: int | None = None
    message: str = ""


def finding_of(line: str, texts: Mapping[str, str]) -> Finding:
    file, _, rest = line.partition(":")
    number, _, message = rest.partition(":")
    before, _, quoted = message.partition("'")
    name, _, _ = quoted.partition("'")
    kind = next(reversed(before.split()), "")
    path = posix(file)
    text = texts.get(path)
    if not number.isdigit():
        return Finding(line, path, kind, name, message=message.strip())
    if text is None:
        return Finding(line, path, kind, name, int(number), message.strip())
    return Finding(
        line,
        path,
        kind,
        qualified(scopes(text), int(number), name),
        int(number),
        message.strip(),
    )


def run_by_pytest(finding: Finding) -> bool:
    *owners, name = finding.item.split(".")
    in_classes = all(owner.startswith("Test") for owner in owners)
    match finding.kind:
        case "class":
            named = in_classes and name.startswith("Test")
        case "function":
            named = not owners and (
                name.startswith("test_")
                or name in required(PYTEST_HOOKS, "function")
            )
        case "method":
            named = (
                bool(owners)
                and in_classes
                and (
                    name.startswith("test_")
                    or name in required(PYTEST_HOOKS, "method")
                )
            )
        case _:
            named = False
    return named and collected(finding.file)


def drops(entry: ExceptionEntry, finding: Finding) -> bool:
    return entry.covers(UNUSED, finding.file) and (
        not entry.names or finding.item in entry.names
    )


def bound(node: ast.AST) -> FrozenList[tuple[int, str]]:
    match node:
        case ast.ClassDef() | ast.FunctionDef() | ast.AsyncFunctionDef():
            return FrozenList(((node.lineno, node.name),))
        case ast.Name(ctx=ast.Store()):
            return FrozenList(((node.lineno, node.id),))
        case ast.Attribute(ctx=ast.Store()):
            return FrozenList(((node.lineno, node.attr),))
        case ast.alias():
            name, _, _ = (node.asname or node.name).partition(".")
            return FrozenList(((node.lineno, name),))
        case ast.arg():
            return FrozenList(((node.lineno, node.arg),))
        case _:
            return FrozenList()


def items(text: str) -> FrozenList[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return FrozenList()
    found = scopes(text)
    return FrozenList(
        qualified(found, *binding)
        for node in ast.walk(tree)
        for binding in bound(node)
    )


@dataclass(frozen=True, slots=True)
class Swept:
    side: Side
    paths: FrozenList[str]
    report: str
    other: FrozenList[str] | None = None


def stale(
    entry: ExceptionEntry,
    findings: Sequence[Finding],
    swept: Swept,
    texts: Mapping[str, str],
) -> FrozenList[str]:
    covered = FrozenList(
        path for file in swept.paths if matches(path := posix(file), entry.path)
    )
    here = FrozenList(path for path in covered if side_of(path) == swept.side)
    if not here:
        return FrozenList()
    defined_here = FrozenList(
        item for path in here for item in items(text(texts, path))
    )
    defined = FrozenList(
        item for path in covered for item in items(text(texts, path))
    )
    return FrozenList(
        (
            f"{EXCEPTIONS} ({entry.path}): unused name `{name}` matches no"
            " finding; fix: remove it from `names`"
        )
        for name in entry.names
        if (name in defined_here or name not in defined)
        and not any(
            finding.item == name and matches(finding.file, entry.path)
            for finding in findings
        )
    )


def vulture_findings(
    lines: Sequence[str], texts: Mapping[str, str]
) -> FrozenList[Finding]:
    return FrozenList(
        finding
        for line in lines
        if not run_by_pytest(finding := finding_of(line, texts))
    )


def filter_vulture(
    swept: Swept, texts: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    entries = exceptions.entries
    findings = vulture_findings(swept.report.splitlines(), texts)
    complete = findings + vulture_findings(swept.other or (), texts)
    kept = FrozenList(
        finding
        for finding in findings
        if not any(drops(entry, finding) for entry in entries)
    )
    paths = FrozenList(posix(path) for path in swept.paths)
    checked = FrozenList(path for path in paths if side_of(path) == swept.side)
    unchecked = FrozenList(
        path
        for path in paths
        if side_of(path) != swept.side and swept.other is None
    )
    broad = FrozenList(
        entry
        for entry in entries
        if entry.rule == UNUSED
        and not entry.names
        and any(matches(path, entry.path) for path in checked)
    )
    stale_broad = stale_issues(
        broad,
        FrozenList(
            ExceptionFinding(finding.file, UNUSED) for finding in complete
        ),
        unchecked,
    )
    unmatched = FrozenList((
        *(f"{issue.path}: {issue.message}" for issue in stale_broad),
        *(
            line
            for entry in named(entries)
            for line in stale(entry, findings, swept, texts)
        ),
    ))
    return replace(
        listing(FrozenList(finding.line for finding in kept) + unmatched),
        findings=FrozenList((
            *(
                Reported(UNUSED, finding.message, finding.file, finding.number)
                for finding in kept
            ),
            *(Reported(UNUSED, line, EXCEPTIONS) for line in unmatched),
        )),
    )


def pairs_tests(
    side: Side, entries: Sequence[ExceptionEntry], paths: Sequence[str]
) -> bool:
    return side == "sources" and mixed_unused(entries, paths)


def swept_outcome(
    swept: Swept,
    texts: Mapping[str, str],
    exceptions: Exceptions,
    *,
    paired: bool,
) -> Outcome:
    outcome = filter_vulture(swept, texts, exceptions)
    failed = bool(outcome.lines) or (paired and swept.other is None)
    return replace(outcome, status=1 if failed else 0)


def vulture_paths(
    paths: Sequence[str], exceptions: Exceptions
) -> FrozenList[str]:
    entries = named(exceptions.entries)
    return FrozenList(
        file
        for file in paths
        if collected(path := posix(file))
        or any(matches(path, entry.path) for entry in entries)
    )


def nextest_config(exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        line
        for glob in exceptions.paths(FLAKY)
        for line in (
            "[[profile.default.overrides]]",
            f"filter = {json.dumps(f'test(#{glob})')}",
            "retries = 1",
        )
    )
