import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.comments import is_source, sources
from checks.base.exceptions import (
    COMMENT,
    EXCEPTION_DOCUMENT,
    EXCEPTIONS,
    RECORD_FORMAT,
    Exceptions,
    Issue,
    load,
    slop_definitions,
    slop_rule_files,
    slop_wanted,
    validate,
)
from checks.base.schema import (
    Malformed,
    Records,
    Wanted,
    decoded,
    recorded,
    sought,
)
from checks.base.stale import Finding, stale_issues
from checks.base.values import Outcome, matches, required, summarized
from checks.rules.repository.comment_rule import comment_issues
from checks.rules.repository.drift import (
    Configuration,
    Snapshot,
    oxlint_inspection_drift,
)
from checks.rules.repository.record_formats import record_format_issues
from checks.rules.repository.suppressions import suppressions, used_attributes
from checks.rules.repository.untyped_adapters import issues as untyped_adapters
from checks.rules.rust.clippy import CLIPPY, clippy_config
from checks.rules.rust.rust_syntax import type_issues
lazy from checks.rules.typescript.typescript_config import OxlintInspection

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.comments import Source
    from checks.base.sides import Language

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


def project_paths(
    configuration: Configuration, files: Sequence[str]
) -> FrozenList[str]:
    language = configuration.language
    return FrozenList(
        dict.fromkeys((
            EXCEPTIONS,
            *configuration.project,
            *(file for file in files if is_source(language, file)),
        ))
    )


@dataclass(frozen=True, slots=True)
class Policy:
    configuration: Configuration
    standards: str
    files: FrozenList[str]
    resolved: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict
    )
    ignored: FrozenList[str] = field(default_factory=FrozenList)

    @property
    def language(self) -> Language:
        return self.configuration.language


def snapshot_of(
    policy: Policy, texts: Mapping[str, str], records: Records
) -> Snapshot:
    project = FrozenOrderedDict(
        (path, text)
        for path in project_paths(policy.configuration, policy.files)
        if (text := texts.get(path)) is not None
    )
    shared = FrozenOrderedDict(
        (path, text)
        for path in policy.configuration.standards
        if (text := texts.get(f"{policy.standards}/{path}")) is not None
    )
    resolved = FrozenOrderedDict(
        (config, text)
        for config, file in policy.resolved.items()
        if (text := texts.get(file)) is not None
    )
    return Snapshot(policy.files, project, shared, resolved, records)


def paths(policy: Policy, exceptions: Exceptions) -> FrozenList[str]:
    shared = (
        f"{policy.standards}/{path}" for path in policy.configuration.standards
    )
    definitions = (
        slop_rule_files(policy.standards, exceptions).values()
        if policy.language == "python"
        else ()
    )
    return FrozenList((
        *project_paths(policy.configuration, policy.files),
        *shared,
        *policy.resolved.values(),
        *definitions,
    ))


def ignored(policy: Policy) -> FrozenList[Issue]:
    return FrozenList(
        Issue(
            path,
            (
                "git ignores this tracked file, which hides it from the checks;"
                " fix: stop ignoring it, or remove it from git"
            ),
        )
        for path in policy.ignored
    )


def oxlint_validate(
    inspection: OxlintInspection | Malformed, exceptions: Exceptions
) -> Outcome:
    issues = oxlint_inspection_drift(
        "oxlint.config.ts", "typescript/oxlint.config.ts", inspection
    )
    lines = FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in issues
        if not exceptions.covers(issue.rule, issue.path)
    )
    return Outcome(lines, int(bool(lines)))


def stale_drift(
    exceptions: Exceptions, found: Sequence[Issue]
) -> FrozenList[Issue]:
    return FrozenList(
        Issue(
            f"{EXCEPTIONS} ({entry.path}, {entry.rule})",
            "matches no drift; fix: remove the entry",
        )
        for entry in exceptions.entries
        if entry.rule.startswith("drift:")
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


def wanted(
    policy: Policy,
    texts: Mapping[str, str],
    records: Records,
    configured: Sequence[Wanted],
) -> FrozenList[Wanted]:
    document = sought(EXCEPTION_DOCUMENT, texts.get(EXCEPTIONS))
    asked = document + FrozenList(configured)
    if not all(item in records for item in document):
        return asked
    exceptions = load(
        recorded(records, EXCEPTION_DOCUMENT, texts.get(EXCEPTIONS))
    )
    return asked + slop_wanted(
        slop_rule_files(policy.standards, exceptions), texts
    )


def run(
    policy: Policy,
    texts: Mapping[str, str],
    records: Records,
    found: Sequence[Issue],
) -> Outcome:
    language = policy.language
    snapshot = snapshot_of(policy, texts, records)
    exceptions = load(
        recorded(records, EXCEPTION_DOCUMENT, texts.get(EXCEPTIONS))
    )
    parsed = sources(language, snapshot.project)
    attributes = used_attributes(parsed)
    drifted = FrozenList(
        issue
        for issue in found
        if not exceptions.covers(issue.rule, issue.path)
    )
    banned_types = (
        clippy_config(
            decoded(
                records, CLIPPY, snapshot.standards.get("rust/clippy.toml", "")
            )
        ).disallowed_types
        if language == "rust"
        else ()
    )
    slop = slop_definitions(
        slop_rule_files(policy.standards, exceptions), texts, records
    )
    source_issues = FrozenList((
        *comment_issues(language, parsed),
        *debug_tag_issues(parsed),
        *record_format_issues(parsed),
        *type_issues(parsed, banned_types),
        *test_module_issues(parsed),
        *untyped_adapters(parsed),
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
        *stale_drift(exceptions, found),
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
        *ignored(policy),
    )
    return summarized(
        FrozenList(f"{issue.path}: {issue.message}" for issue in issues)
    )
