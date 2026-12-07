import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.catalog import validate
from checks.base.comments import is_source
from checks.base.exceptions import (
    COMMENT,
    EXCEPTION_DOCUMENT,
    EXCEPTIONS,
    RECORD_FORMAT,
    Exceptions,
    Issue,
    SlopKey,
    load,
    slop_definitions,
    slop_rule_files,
    slop_wanted,
)
from checks.base.schema import Records, Wanted, recorded, sought
from checks.base.stale import Finding, stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, matches, required, summarized
from checks.rules.repository.comment_rule import comment_issues
from checks.rules.repository.drift import Configuration, Snapshot
from checks.rules.repository.record_formats import record_format_issues
from checks.rules.repository.suppressions import suppressions, used_attributes
from checks.rules.repository.untyped_adapters import issues as untyped_adapters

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


def shared_path(policy: Policy, path: str) -> str:
    return f"{policy.configuration.home or policy.standards}/{path}"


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
        if (text := texts.get(shared_path(policy, path))) is not None
    )
    resolved = FrozenOrderedDict(
        (config, text)
        for config, file in policy.resolved.items()
        if (text := texts.get(file)) is not None
    )
    return Snapshot(policy.files, project, shared, resolved, records)


def slop_files(
    policy: Policy, exceptions: Exceptions
) -> FrozenOrderedDict[SlopKey, str]:
    rules = policy.configuration.slop
    if not rules:
        return FrozenOrderedDict()
    return slop_rule_files(shared_path(policy, rules), exceptions)


def paths(policy: Policy, exceptions: Exceptions) -> FrozenList[str]:
    shared = (
        shared_path(policy, path) for path in policy.configuration.standards
    )
    return FrozenList((
        *project_paths(policy.configuration, policy.files),
        *shared,
        *policy.resolved.values(),
        *slop_files(policy, exceptions).values(),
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


def found_in(issue: Issue) -> Reported:
    path, _, line = issue.path.rpartition(":")
    if not line.isdecimal():
        return Reported(issue.rule, issue.message, issue.path)
    return Reported(issue.rule, issue.message, path, int(line))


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
    return asked + slop_wanted(slop_files(policy, exceptions), texts)


@dataclass(frozen=True, slots=True)
class Judged:
    drifted: FrozenList[Issue]
    parsed: FrozenOrderedDict[str, Source]
    sourced: FrozenList[Issue]


def run(
    policy: Policy, texts: Mapping[str, str], records: Records, judged: Judged
) -> Outcome:
    language = policy.language
    found, parsed = judged.drifted, judged.parsed
    exceptions = load(
        recorded(records, EXCEPTION_DOCUMENT, texts.get(EXCEPTIONS))
    )
    attributes = used_attributes(parsed)
    drifted = FrozenList(
        issue
        for issue in found
        if not exceptions.covers(issue.rule, issue.path)
    )
    slop = slop_definitions(slop_files(policy, exceptions), texts, records)
    source_issues = FrozenList((
        *comment_issues(language, parsed),
        *debug_tag_issues(parsed),
        *record_format_issues(parsed),
        *judged.sourced,
        *test_module_issues(parsed),
        *untyped_adapters(parsed),
    ))
    unchecked = FrozenList(
        path
        for path in policy.files
        if is_source(language, path)
        and (path not in parsed or not required(parsed, path).complete)
    )
    raw = FrozenList(
        Finding(source_path(issue), issue.rule)
        for issue in source_issues
        if issue.rule
    )
    issues = (
        *validate(
            policy.configuration.rules,
            exceptions,
            policy.files,
            attributes,
            slop,
        ),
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
    return replace(
        summarized(
            FrozenList(f"{issue.path}: {issue.message}" for issue in issues)
        ),
        findings=FrozenList(found_in(issue) for issue in issues if issue.rule),
    )
