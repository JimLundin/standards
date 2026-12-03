import re
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.clippy import CLIPPY, clippy_config
from checks.core.comment_rule import comment_issues
from checks.core.comments import is_source, sources
from checks.core.drift import (
    DRIFT,
    PROJECT_FILES,
    STANDARD_FILES,
    WANTED,
    Snapshot,
    oxlint_inspection_drift,
)
from checks.core.exceptions import (
    COMMENT,
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    RECORD_FORMAT,
    SLOP_DEFINITION,
    Exceptions,
    Issue,
    exceptions_in,
    kind,
    slop_definitions,
    slop_rule_files,
    validate,
)
from checks.core.record_formats import record_format_issues
from checks.core.rust_syntax import type_issues
from checks.core.stale import Finding, stale_issues
from checks.core.suppressions import suppressions, used_attributes
from checks.core.typescript_config import OXLINT_INSPECTION
from checks.core.untyped_adapters import issues as untyped_adapters
from checks.core.values import (
    Document,
    Inputs,
    Outcome,
    Request,
    accepted,
    matches,
    operands,
    options,
    required,
    summarized,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.core.comments import Source

DEBUG_TAG = re.compile(r"\[DEBUG-[^\s\[\]]{4}\]")
INLINE_TESTS = (
    "inline test module; fix: move its tests to `tests/` to test the public"
    " API, or to a file of their own, such as `tests.rs`, declared with"
    " `#[cfg(test)] mod tests;`"
)
INTEGRATION_TESTS = "**/tests/**"
WRAPPED_TESTS = (
    "test-only module in a file under `tests/`, which cargo builds only for"
    " tests; fix: replace the wrapper with `#![cfg(test)]` at the top of the"
    " file when its helpers need clippy's test allowances, or drop it and"
    " keep the tests"
)


def project_paths(language: str, files: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        dict.fromkeys((
            EXCEPTIONS,
            *required(PROJECT_FILES, language),
            *(file for file in files if is_source(language, file)),
        ))
    )


def resolved_files(arguments: Sequence[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (config, file)
        for option in options(arguments, "--resolved=")
        for config, _, file in (option.partition("="),)
    )


def snapshot_of(arguments: Sequence[str], inputs: Inputs) -> Snapshot:
    language, standards, *files = operands(arguments)
    project = FrozenOrderedDict(
        (path, text)
        for path in project_paths(language, files)
        if (text := inputs.texts.get(path)) is not None
    )
    shared = FrozenOrderedDict(
        (path, text)
        for path in required(STANDARD_FILES, language)
        if (text := inputs.texts.get(f"{standards}/{path}")) is not None
    )
    resolved = FrozenOrderedDict(
        (config, text)
        for config, file in resolved_files(arguments).items()
        if (text := inputs.texts.get(file)) is not None
    )
    return Snapshot(
        FrozenList(files), project, shared, resolved, inputs.records
    )


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    language, standards, *files = operands(arguments)
    shared = (
        f"{standards}/{path}" for path in required(STANDARD_FILES, language)
    )
    definitions = (
        slop_rule_files(standards, exceptions_in(inputs)).values()
        if language == "python"
        else ()
    )
    return Request(
        FrozenList((
            *project_paths(language, files),
            *shared,
            *resolved_files(arguments).values(),
            *definitions,
        )),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            *(Document(path, SLOP_DEFINITION) for path in definitions),
        )),
        wanted=required(WANTED, language)(snapshot_of(arguments, inputs)),
    )


def ignored(arguments: Sequence[str]) -> FrozenList[Issue]:
    return FrozenList(
        Issue(
            path,
            (
                "git ignores this tracked file, which hides it from the checks;"
                " fix: stop ignoring it, or remove it from git"
            ),
        )
        for path in options(arguments, "--ignored=")
    )


def oxlint_validate_request(
    arguments: Sequence[str], _inputs: Inputs
) -> Request:
    return Request(
        FrozenList((EXCEPTIONS, *operands(arguments))),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            *(Document(path, OXLINT_INSPECTION) for path in arguments),
        )),
    )


def oxlint_validate(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    (inspection,) = arguments
    exceptions = exceptions_in(inputs)
    issues = oxlint_inspection_drift(
        "oxlint.config.ts",
        "typescript/oxlint.config.ts",
        accepted(
            inputs.records,
            OXLINT_INSPECTION,
            required(inputs.texts, inspection),
        ),
    )
    lines = FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in issues
        if not exceptions.covers(issue.rule, issue.path)
    )
    return Outcome(lines, int(bool(lines)))


def stale_drift(
    language: str, exceptions: Exceptions, found: Sequence[Issue]
) -> FrozenList[Issue]:
    return FrozenList(
        Issue(
            f"{EXCEPTIONS} ({entry.path}, {entry.rule})",
            "matches no drift; fix: remove the entry",
        )
        for entry in exceptions.entries
        if kind(language, entry.rule) == "drift"
        and not any(entry.covers(issue.rule, issue.path) for issue in found)
    )


def debug_tag_issues(sources: Mapping[str, Source]) -> Iterator[Issue]:
    yield from (
        Issue(
            f"{file}:{line}",
            f"leftover debug tag {tag.group()}; fix: remove the temporary instrumentation",
        )
        for file, source in sources.items()
        for line, text in enumerate(source.text.splitlines(), start=1)
        for tag in DEBUG_TAG.finditer(text)
    )


def test_module_issues(sources: Mapping[str, Source]) -> Iterator[Issue]:
    yield from (
        Issue(
            f"{file}:{line}",
            WRAPPED_TESTS if matches(file, INTEGRATION_TESTS) else INLINE_TESTS,
        )
        for file, source in sources.items()
        for line in source.test_modules
    )


def source_path(issue: Issue) -> str:
    path, _, _ = issue.path.rpartition(":")
    return path


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    language, standards, *_ = operands(arguments)
    snapshot = snapshot_of(arguments, inputs)
    exceptions = exceptions_in(inputs)
    parsed = sources(language, snapshot.project)
    attributes = used_attributes(parsed)
    found = FrozenList(required(DRIFT, language)(snapshot))
    drifted = FrozenList(
        issue
        for issue in found
        if not exceptions.covers(issue.rule, issue.path)
    )
    banned_types = (
        clippy_config(
            accepted(
                inputs.records,
                CLIPPY,
                snapshot.standards.get("rust/clippy.toml", ""),
            )
        ).disallowed_types
        if language == "rust"
        else ()
    )
    slop = (
        slop_definitions(
            slop_rule_files(standards, exceptions), inputs.texts, inputs.records
        )
        if language == "python"
        else ()
    )
    source_issues = FrozenList((
        *comment_issues(language, parsed),
        *debug_tag_issues(parsed),
        *record_format_issues(parsed),
        *type_issues(parsed, banned_types),
        *test_module_issues(parsed),
        *(untyped_adapters(parsed) if language == "python" else ()),
    ))
    unchecked = FrozenList(
        path
        for path in snapshot.files
        if is_source(language, path)
        and (path not in parsed or not required(parsed, path).complete)
    )
    raw = FrozenList(
        Finding(source_path(issue), issue.rule)
        for issue in source_issues
        if issue.rule
    )
    issues = (
        *validate(language, exceptions, snapshot.files, attributes, slop),
        *stale_drift(language, exceptions, found),
        *suppressions(language, parsed, exceptions),
        *(
            issue
            for issue in source_issues
            if not issue.rule
            or not exceptions.covers(issue.rule, source_path(issue))
        ),
        *stale_issues(
            FrozenList(
                entry
                for entry in exceptions.entries
                if entry.rule in {COMMENT, RECORD_FORMAT}
                and any(matches(path, entry.path) for path in parsed)
            ),
            raw,
            unchecked,
        ),
        *drifted,
        *ignored(arguments),
    )
    return summarized(
        FrozenList(f"{issue.path}: {issue.message}" for issue in issues)
    )
