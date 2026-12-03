import ast
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from ordered.types import FrozenList

from checks.core.exceptions import (
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    Exceptions,
    kind,
    python_finding_key,
)
from checks.core.stale import Finding as ExceptionFinding
from checks.core.stale import stale_issues
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    matches,
    posix,
    summarized,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.core.exceptions import ExceptionKey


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


def describe(path: str, finding: Finding) -> str:
    location = f"{path}:{finding.line}:{finding.column + 1}"
    key = finding.key()
    code = finding.code if isinstance(key, str) else key.display()
    return f"{location}: {code} {finding.message}"


def excepted(path: str, finding: Finding, exceptions: Exceptions) -> bool:
    return exceptions.covers(finding.key(), path)


def reported(
    path: str, findings: Sequence[Finding], exceptions: Exceptions
) -> Iterator[str]:
    yield from (
        describe(path, finding)
        for finding in sorted(findings, key=lambda f: (f.line, f.column))
        if not excepted(path, finding, exceptions)
    )


def stale_lines(
    family: str,
    paths: Sequence[str],
    exceptions: Exceptions,
    found: Sequence[ExceptionFinding],
    unchecked: Sequence[str] = (),
) -> FrozenList[str]:
    entries = FrozenList(
        entry
        for entry in exceptions.entries
        if kind("python", entry.rule) == family
        and any(matches(path, entry.path) for path in paths)
    )
    return FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in stale_issues(entries, found, unchecked)
    )


def completed(
    family: str, found: Mapping[str, Sequence[Finding]], exceptions: Exceptions
) -> Outcome:
    evidence = FrozenList(
        ExceptionFinding(path, finding.key())
        for path, findings in found.items()
        for finding in findings
    )
    return summarized(
        FrozenList((
            *(
                line
                for path, findings in found.items()
                for line in reported(path, findings, exceptions)
            ),
            *stale_lines(family, FrozenList(found), exceptions, evidence),
        ))
    )


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(
        FrozenList((EXCEPTIONS, *arguments)),
        documents=FrozenList((EXCEPTIONS_FILE,)),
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
        case ast.Name(id=name):
            return name
        case ast.Attribute(value=value, attr=attribute):
            base = dotted(value)
            return f"{base}.{attribute}" if base is not None else None
        case _:
            return None


def name_of(node: ast.AST) -> str | None:
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
        case ast.Call(func=callee):
            return name_of(callee)
        case _:
            return None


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
