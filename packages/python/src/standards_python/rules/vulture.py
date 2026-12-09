from ast import (
    AST,
    AsyncFunctionDef,
    Attribute,
    ClassDef,
    FunctionDef,
    Name,
    Store,
    arg,
    parse,
    walk,
)
from ast import alias as import_alias
from dataclasses import replace
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import (
    EXCEPTIONS,
    UNUSED,
    ExceptionEntry,
    Exceptions,
    mixed_unused,
    named,
)
from checks.base.sides import collected, side_of
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import issue_line, stale_exceptions
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, listing, matches, posix, required, text
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
lazy from checks.base.sides import Side

PYTEST_HOOKS: Final = FrozenOrderedDict({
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


@final
@record
class Scope:
    name: str
    start: int
    header: int
    end: int


def scopes(text: str) -> FrozenList[Scope]:
    try:
        tree = parse(text)
    except SyntaxError:
        return FrozenList()
    return FrozenList(
        Scope(
            name=node.name,
            start=min(
                (decorator.lineno for decorator in node.decorator_list),
                default=node.lineno,
            ),
            header=node.lineno,
            end=node.end_lineno or node.lineno,
        )
        for node in walk(tree)
        if isinstance(node, ClassDef | FunctionDef | AsyncFunctionDef)
    )


def qualified(found: Sequence[Scope], *, line: int, name: str) -> str:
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


@final
@record
class Finding:
    line: str
    file: str
    kind: str
    item: str
    number: int | None = None
    message: str = ""


def finding_of(line: str, *, texts: Mapping[str, str]) -> Finding:
    file, _, rest = line.partition(":")
    number, _, message = rest.partition(":")
    before, _, quoted = message.partition("'")
    name, _, _ = quoted.partition("'")
    kind = next(reversed(before.split()), "")
    path = posix(file)
    text = texts.get(path)
    if not number.isdigit():
        return Finding(
            line=line, file=path, kind=kind, item=name, message=message.strip()
        )
    if text is None:
        return Finding(
            line=line,
            file=path,
            kind=kind,
            item=name,
            number=int(number),
            message=message.strip(),
        )
    return Finding(
        line=line,
        file=path,
        kind=kind,
        item=qualified(scopes(text), line=int(number), name=name),
        number=int(number),
        message=message.strip(),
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
                or name in required(PYTEST_HOOKS, key="function")
            )
        case "method":
            named = (
                bool(owners)
                and in_classes
                and (
                    name.startswith("test_")
                    or name in required(PYTEST_HOOKS, key="method")
                )
            )
        case _:
            named = False
    return named and collected(finding.file)


def drops(entry: ExceptionEntry, *, finding: Finding) -> bool:
    return entry.covers(UNUSED, path=finding.file) and (
        not entry.names or finding.item in entry.names
    )


def bound(node: AST) -> FrozenList[tuple[int, str]]:
    match node:
        case ClassDef() | FunctionDef() | AsyncFunctionDef():
            return FrozenList(((node.lineno, node.name),))
        case Name(ctx=Store()):
            return FrozenList(((node.lineno, node.id),))
        case Attribute(ctx=Store()):
            return FrozenList(((node.lineno, node.attr),))
        case import_alias():
            name, _, _ = (node.asname or node.name).partition(".")
            return FrozenList(((node.lineno, name),))
        case arg():
            return FrozenList(((node.lineno, node.arg),))
        case _:
            return FrozenList()


def items(text: str) -> FrozenList[str]:
    try:
        tree = parse(text)
    except SyntaxError:
        return FrozenList()
    found = scopes(text)
    return FrozenList(
        qualified(found, line=line, name=name)
        for node in walk(tree)
        for line, name in bound(node)
    )


@final
@record
class Swept:
    side: Side
    paths: FrozenList[str]
    report: str
    other: FrozenList[str] | None = None


def stale(
    entry: ExceptionEntry,
    *,
    findings: Sequence[Finding],
    swept: Swept,
    texts: Mapping[str, str],
) -> FrozenList[str]:
    covered = FrozenList(
        path
        for file in swept.paths
        if matches(path := posix(file), glob=entry.path)
    )
    here = FrozenList(path for path in covered if side_of(path) == swept.side)
    if not here:
        return FrozenList()
    defined_here = FrozenList(
        item for path in here for item in items(text(texts, path=path))
    )
    defined = FrozenList(
        item for path in covered for item in items(text(texts, path=path))
    )
    return FrozenList(
        (
            f"{EXCEPTIONS} ({entry.path}): unused name `{name}` matches no"
            " finding; fix: remove it from `names`"
        )
        for name in entry.names
        if (name in defined_here or name not in defined)
        and not any(
            finding.item == name and matches(finding.file, glob=entry.path)
            for finding in findings
        )
    )


def vulture_findings(
    lines: Sequence[str], *, texts: Mapping[str, str]
) -> FrozenList[Finding]:
    return FrozenList(
        finding
        for line in lines
        if not run_by_pytest(finding := finding_of(line, texts=texts))
    )


def broad_entry(entry: ExceptionEntry, *, checked: Sequence[str]) -> bool:
    return (
        entry.rule == UNUSED
        and not entry.names
        and any(matches(path, glob=entry.path) for path in checked)
    )


def filter_vulture(
    swept: Swept, *, texts: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    entries = exceptions.entries
    findings = vulture_findings(swept.report.splitlines(), texts=texts)
    complete = findings + vulture_findings(swept.other or (), texts=texts)
    kept = FrozenList(
        finding
        for finding in findings
        if not any(drops(entry, finding=finding) for entry in entries)
    )
    paths = FrozenList(posix(path) for path in swept.paths)
    checked = FrozenList(path for path in paths if side_of(path) == swept.side)
    unchecked = FrozenList(
        path
        for path in paths
        if side_of(path) != swept.side and swept.other is None
    )
    broad = FrozenList(
        entry for entry in entries if broad_entry(entry, checked=checked)
    )
    stale_broad = stale_exceptions(
        broad,
        found=FrozenList(
            ExceptionFinding(path=finding.file, rule=UNUSED)
            for finding in complete
        ),
        unchecked=unchecked,
    )
    unmatched = FrozenList((
        *map(issue_line, stale_broad),
        *(
            line
            for entry in named(entries)
            for line in stale(
                entry, findings=findings, swept=swept, texts=texts
            )
        ),
    ))
    return replace(
        listing(FrozenList(finding.line for finding in kept) + unmatched),
        findings=FrozenList((
            *(
                Reported(
                    rule=UNUSED,
                    message=finding.message,
                    path=finding.file,
                    line=finding.number,
                )
                for finding in kept
            ),
            *(
                Reported(rule=UNUSED, message=line, path=EXCEPTIONS)
                for line in unmatched
            ),
        )),
    )


def pairs_tests(
    side: Side, *, entries: Sequence[ExceptionEntry], paths: Sequence[str]
) -> bool:
    return side == "sources" and mixed_unused(entries, paths=paths)


def swept_outcome(
    swept: Swept,
    *,
    texts: Mapping[str, str],
    exceptions: Exceptions,
    paired: bool,
) -> Outcome:
    outcome = filter_vulture(swept, texts=texts, exceptions=exceptions)
    failed = bool(outcome.lines) or (paired and swept.other is None)
    return replace(outcome, status=1 if failed else 0)


def vulture_paths(
    paths: Sequence[str], *, exceptions: Exceptions
) -> FrozenList[str]:
    entries = named(exceptions.entries)
    return FrozenList(
        file
        for file in paths
        if collected(path := posix(file))
        or any(matches(path, glob=entry.path) for entry in entries)
    )
