import ast
from dataclasses import dataclass, replace
from itertools import starmap
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from checks.base.exceptions import (
    EXCEPTIONS,
    ExceptionEntry,
    Exceptions,
    Issue,
    python_finding_key,
)
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, matches, posix, summarized
from ordered.types import FrozenList

from standards_python.rules.catalog import PYTHON_RULES

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.exceptions import ExceptionKey


@dataclass(frozen=True, slots=True)
class Rule:
    code: str
    advice: str


@dataclass(frozen=True, slots=True)
class Finding:
    line: int
    column: int
    code: str
    message: str
    scope: str = ""

    def key(self) -> ExceptionKey:
        return python_finding_key(self.code, self.scope)


@dataclass(frozen=True, slots=True)
class Source:
    module: str
    package: bool = False


def code_of(finding: Finding) -> str:
    key = finding.key()
    return finding.code if isinstance(key, str) else key.display()


def rule_of(finding: Finding) -> str:
    key = finding.key()
    return key if isinstance(key, str) else key.written()


def describe(path: str, finding: Finding) -> str:
    location = f"{path}:{finding.line}:{finding.column + 1}"
    return f"{location}: {code_of(finding)} {finding.message}"


def excepted(path: str, finding: Finding, exceptions: Exceptions) -> bool:
    return exceptions.covers(finding.key(), path)


def kept(
    path: str, findings: Sequence[Finding], exceptions: Exceptions
) -> Iterator[Finding]:
    yield from (
        finding
        for finding in sorted(findings, key=lambda f: (f.line, f.column))
        if not excepted(path, finding, exceptions)
    )


def stale_found(
    family: str,
    paths: Sequence[str],
    exceptions: Exceptions,
    found: Sequence[ExceptionFinding],
    unchecked: Sequence[str] = (),
) -> FrozenList[Issue]:
    entries = stale_entries(family, paths, exceptions)
    return stale_issues(entries, found, unchecked)


def stale_entries(
    family: str, paths: Sequence[str], exceptions: Exceptions
) -> FrozenList[ExceptionEntry]:
    return FrozenList(
        entry
        for entry in exceptions.entries
        if PYTHON_RULES.kind(entry.rule) == family
        and any(matches(path, entry.path) for path in paths)
    )


def stale_line(issue: Issue) -> str:
    return f"{issue.path}: {issue.message}"


def stale_finding(family: str, issue: Issue) -> Reported:
    return Reported(family, stale_line(issue), EXCEPTIONS)


def concluded(
    family: str, found: Sequence[tuple[str, Finding]], stale: Sequence[Issue]
) -> Outcome:
    outcome = summarized(
        FrozenList((
            *starmap(describe, found),
            *(stale_line(issue) for issue in stale),
        ))
    )
    return replace(
        outcome,
        findings=FrozenList((
            *(
                Reported(rule_of(finding), finding.message, path, finding.line)
                for path, finding in found
            ),
            *(stale_finding(family, issue) for issue in stale),
        )),
    )


def completed(
    family: str, found: Mapping[str, Sequence[Finding]], exceptions: Exceptions
) -> Outcome:
    evidence = FrozenList(
        ExceptionFinding(path, finding.key())
        for path, findings in found.items()
        for finding in findings
    )
    return concluded(
        family,
        FrozenList(
            (path, finding)
            for path, findings in found.items()
            for finding in kept(path, findings, exceptions)
        ),
        stale_found(family, FrozenList(found), exceptions, evidence),
    )


def parameters(arguments: ast.arguments) -> FrozenList[ast.arg]:
    return FrozenList((
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        *filter(None, (arguments.vararg, arguments.kwarg)),
    ))


def unquoted(text: str) -> Iterator[ast.expr]:
    try:
        parsed = ast.parse(text, mode="eval")
    except SyntaxError:
        return
    yield parsed.body


def dotted(node: ast.AST) -> str | None:
    match node:
        case ast.Attribute(value=value, attr=attribute):
            base = dotted(value)
            return f"{base}.{attribute}" if base is not None else None
        case _:
            return node.id if isinstance(node, ast.Name) else None


def name_of(node: ast.AST) -> str | None:
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
        case _:
            return name_of(node.func) if isinstance(node, ast.Call) else None


def source(path: str) -> Source:
    file = PurePosixPath(posix(path)).with_suffix("")
    package = file.name == "__init__"
    parts = (file.parent if package else file).parts
    match parts:
        case ("src", *inside):
            module = ".".join(inside)
        case _:
            module = ".".join(parts)
    return Source(module, package=package)


def resolve(node: ast.ImportFrom, origin: Source) -> str:
    if node.level == 0:
        return str(node.module)
    enclosing, _, _ = origin.module.rpartition(".")
    base = origin.module if origin.package else enclosing
    for _ in range(node.level - 1):
        base, _, _ = base.rpartition(".")
    return ".".join(part for part in (base, node.module) if part)
