import re
from dataclasses import replace
from typing import TYPE_CHECKING
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.core.cargo import (
    CargoMetadata,
    CompilerMessage,
    Diagnostic,
    Library,
    cargo_records,
    cargo_wanted,
    core_packages,
    library_of,
    metadata_at,
    metadata_document,
    relative,
)
from checks.core.clippy import KEEP_PLAIN, POINTERS
from checks.core.exceptions import (
    BOX,
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    exceptions_in,
)
from checks.core.rust_api import Finding
from checks.core.stale import Finding as ExceptionFinding
from checks.core.stale import stale_issues
from checks.core.values import (
    Inputs,
    Outcome,
    Records,
    Request,
    normalized,
    operands,
    summarized,
    text,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

NO_POINTER = (
    f"{KEEP_PLAIN}, or, if it can't apply, a `box` exception with its reason"
)
BUILDS_NO_STD = "make the core build under `#![no_std]`, moving what needs std into the shell"
DISALLOWED = "clippy::disallowed_types"
QUOTED = re.compile(r"`([^`]+)`")
NO_STD = re.compile(r"#!\[(?:no_std|cfg_attr\(not\(test\),\s*no_std\))\]")
STD = re.compile(r"\bextern\s+crate\s+std\b")
TEST_ONLY = "#[cfg(test)]"
UNCONDITIONAL = (
    "the root doesn't declare `#![no_std]` unconditionally; fix: put"
    " `#![no_std]` at the top of the root"
)
TESTS_ONLY = (
    f"`extern crate std` outside `{TEST_ONLY}`; fix: put `{TEST_ONLY}` on"
    " the line before it, and move the I/O into the shell"
)


def libraries(metadata: CargoMetadata) -> FrozenList[Library]:
    root = metadata.root
    return FrozenList(
        library
        for package in core_packages(metadata.packages)
        for library in library_of(package, root)
    )


def core_files(
    found: Sequence[Library], files: Sequence[str]
) -> FrozenList[str]:
    return FrozenList(
        file for file in files if any(library.holds(file) for library in found)
    )


def code_lines(source: str) -> FrozenList[str]:
    return FrozenList(
        code.strip()
        for line in source.splitlines()
        for code, _, _ in (line.partition("//"),)
    )


def std_findings(path: str, source: str) -> Iterator[Finding]:
    code = FrozenList(
        (number, line)
        for number, line in enumerate(code_lines(source), start=1)
        if line
    )
    for index, (number, line) in enumerate(code):
        before = FrozenList(previous for _, previous in code[index - 1 : index])
        if (
            STD.search(line)
            and not line.startswith(TEST_ONLY)
            and TEST_ONLY not in before
        ):
            yield Finding(path, number, TESTS_ONLY)


def source_findings(
    found: Sequence[Library], files: Sequence[str], texts: Mapping[str, str]
) -> Iterator[Finding]:
    for library in found:
        root = texts.get(library.root)
        if root is not None and not any(
            NO_STD.fullmatch(line) for line in code_lines(root)
        ):
            yield Finding(library.root, 1, UNCONDITIONAL)
    for file in core_files(found, files):
        yield from std_findings(file, text(texts, file))


def primary(message: Diagnostic, root: str) -> Finding | None:
    span = next((span for span in message.spans if span.is_primary), None)
    return (
        Finding(relative(span.file_name, root), span.line_start or 0)
        if span is not None
        else None
    )


def pointer_of(message: Diagnostic) -> str:
    code = message.code
    named = QUOTED.search(message.message)
    if (
        code is None
        or code.code != DISALLOWED
        or named is None
        or named.group(1) not in POINTERS
    ):
        return ""
    return named.group(1)


def sourceless_at_target_root(where: Finding, target_root: str) -> Finding:
    return where if where.path.endswith(".rs") else Finding(target_root, 1)


def diagnostic_finding(
    record: CompilerMessage, sources: Sequence[str], root: str
) -> Finding | None:
    message = record.message
    where = primary(message, root)
    if where is None:
        return None
    target = record.target.src_path
    if message.level == "error":
        located = sourceless_at_target_root(where, relative(target, root))
        return replace(
            located, message=f"{message.message}; fix: {BUILDS_NO_STD}"
        )
    pointer = pointer_of(message)
    source = normalized(target)
    if not pointer or source not in sources:
        return None
    return replace(
        where, message=f"uses `{pointer}`; fix: {NO_POINTER}", rule=BOX
    )


def diagnostic_findings(
    lines: Sequence[str], records: Records, found: Sequence[Library], root: str
) -> Iterator[Finding]:
    sources = FrozenList(library.source for library in found)
    for record in cargo_records(lines, records):
        if not isinstance(record, CompilerMessage):
            continue
        if (finding := diagnostic_finding(record, sources, root)) is not None:
            yield finding


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    metadata_path, diagnostics, *files = operands(arguments)
    fixed = FrozenList((EXCEPTIONS, metadata_path, diagnostics))
    decoding = FrozenList((EXCEPTIONS_FILE, metadata_document(metadata_path)))
    if metadata_path not in inputs.texts:
        return Request(fixed, documents=decoding)
    found = libraries(metadata_at(inputs, metadata_path))
    roots = FrozenList(library.root for library in found)
    return Request(
        FrozenList(dict.fromkeys((*fixed, *roots, *core_files(found, files)))),
        documents=decoding,
        wanted=cargo_wanted(
            text(inputs.texts, diagnostics).splitlines(), inputs.records
        ),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    metadata_path, diagnostics, *files = operands(arguments)
    metadata = metadata_at(inputs, metadata_path)
    found = libraries(metadata)
    root = metadata.root
    exceptions = exceptions_in(inputs)
    findings = FrozenList((
        *source_findings(found, files, inputs.texts),
        *diagnostic_findings(
            text(inputs.texts, diagnostics).splitlines(),
            inputs.records,
            found,
            root,
        ),
    ))
    pointers = FrozenList(
        ExceptionFinding(finding.path, BOX)
        for finding in findings
        if finding.rule == BOX
    )
    stale = (
        stale_issues(
            FrozenList(
                entry for entry in exceptions.entries if entry.rule == BOX
            ),
            pointers,
        )
        if "--completed" in arguments and diagnostics in inputs.texts
        else FrozenList()
    )
    names = " ".join(dict.fromkeys(library.name for library in found))
    return summarized(
        FrozenList(
            f"{finding.path}:{finding.line}: {finding.message}"
            for finding in sorted(
                dict.fromkeys(findings),
                key=lambda f: (f.path, f.line, f.message),
            )
            if not exceptions.covers(finding.rule, finding.path)
        )
        + FrozenList(f"{issue.path}: {issue.message}" for issue in stale),
        f"no_std: {names}" if names else "no libraries",
    )
