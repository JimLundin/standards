from re import compile as regex
from typing import Final, TypedDict, final
lazy from collections.abc import Iterator, Sequence

from checks.base.exceptions import UNUSED, ExceptionEntry, Exceptions, Issue
from checks.base.items import UNNAMED
from checks.base.schema import JsonValue, Malformed
from checks.base.stale import Finding, reported, stale_exceptions
from checks.base.values import Outcome, normalized
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, collected

from standards_typescript.rules.catalog import (
    TYPESCRIPT_PURITY,
    TYPESCRIPT_RULES,
    oxlint_rule,
)
from standards_typescript.rules.typescript_layers import (
    CORE,
    IMPORT_RULE,
    LAYER_LINT_RULES,
    within,
)

RULE: Final = regex(r"([^()]+)\(([^()]+)\)")
IMPORT: Final = regex(r"(?: from )?'([^']+)' (?:import is|is) restricted")
RESTRICTED: Final = f"lint/eslint/{IMPORT_RULE}"


@final
@record
class Diagnostic:
    filename: str
    message: str
    code: str | None = None
    help: str | None = None


@final
@record
class LintReport:
    diagnostics: Sequence[Diagnostic]


def result(issues: Sequence[Issue]) -> Outcome:
    if not issues:
        return Outcome()
    return reported((), stale=issues)


def lint_findings(
    diagnostics: Sequence[Diagnostic], *, entries: Sequence[ExceptionEntry]
) -> Iterator[Finding]:
    for item in diagnostics:
        path = normalized(item.filename)
        code = RULE.fullmatch(item.code) if item.code else None
        if code is None:
            continue
        plugin, name = code.groups()
        rule = f"lint/{plugin}/{name}"
        yield Finding(path=path, rule=rule, item=UNNAMED)
        if rule == RESTRICTED and item.help == CORE:
            yield from purity_findings(item.message, path=path, entries=entries)


def purity_findings(
    message: str, *, path: str, entries: Sequence[ExceptionEntry]
) -> Iterator[Finding]:
    module = IMPORT.search(message)
    if module is None or module.group(1).startswith("."):
        return
    yield from (
        Finding(path=path, rule=entry.rule, item=UNNAMED)
        for entry in entries
        if (purity := TYPESCRIPT_PURITY.fullmatch(entry.rule))
        and within(module.group(1), root=purity.group(1))
    )


@final
@record
class Audit:
    report: Result[LintReport, Malformed]
    scope: str


def lint_report(
    audit: Audit, *, files: Sequence[str]
) -> Result[tuple[Sequence[Diagnostic], FrozenList[str]], Malformed]:
    report = audit.report
    if isinstance(report, Err):
        return report
    diagnostics = report.value.diagnostics
    checked = FrozenOrderedSet(
        normalized(path) for path in audit.scope.splitlines()
    )
    unchecked = FrozenList(
        path for path in files if path not in checked
    ) + FrozenList(
        normalized(item.filename) for item in diagnostics if not item.code
    )
    return Ok(value=(diagnostics, unchecked))


@final
@record
class LintRule:
    scope: str
    value: str
    type_aware: bool


@final
@record
class LintAudit:
    main: Audit
    imports: Audit | None = None
    untyped_rules: Result[Sequence[LintRule], Malformed] | None = None


def lint_entries(
    audit: LintAudit, *, exceptions: Exceptions
) -> Result[FrozenList[ExceptionEntry], Malformed]:
    entries = audited_entries("lint", exceptions=exceptions)
    rules = audit.untyped_rules
    if rules is None:
        return Ok(value=entries)
    if isinstance(rules, Err):
        return rules
    skipped = FrozenOrderedSet(
        f"lint/{rule.scope}/{rule.value}"
        for rule in rules.value
        if rule.type_aware
    )
    return Ok(
        value=FrozenList(
            entry for entry in entries if entry.rule not in skipped
        )
    )


def lint(
    audit: LintAudit, *, files: Sequence[str], exceptions: Exceptions
) -> Result[Outcome, Malformed]:
    audited = lint_entries(audit, exceptions=exceptions)
    if isinstance(audited, Err):
        return audited
    main = lint_report(audit.main, files=files)
    if isinstance(main, Err):
        return main
    entries = audited.value
    diagnostics, unchecked = main.value
    found = FrozenList(lint_findings(diagnostics, entries=entries))
    if audit.imports is None:
        return Ok(
            value=result(
                stale_exceptions(entries, found=found, unchecked=unchecked)
            )
        )
    imports = lint_report(audit.imports, files=files)
    if isinstance(imports, Err):
        return imports
    imported, unchecked_imports = imports.value
    standard = FrozenList(entry for entry in entries if not layer_entry(entry))
    layer_entries = FrozenList(entry for entry in entries if layer_entry(entry))
    return Ok(
        value=result(
            stale_exceptions(standard, found=found, unchecked=unchecked)
            + stale_exceptions(
                layer_entries,
                found=found
                + FrozenList(lint_findings(imported, entries=layer_entries)),
                unchecked=unchecked + unchecked_imports,
            )
        )
    )


def layer_entry(entry: ExceptionEntry) -> bool:
    return (
        oxlint_rule(entry.rule) in LAYER_LINT_RULES
        or TYPESCRIPT_RULES.kind(entry.rule) == "purity"
    )


def audited_entries(
    family: str, *, exceptions: Exceptions
) -> FrozenList[ExceptionEntry]:
    entries = exceptions.entries
    if family == "lint":
        return FrozenList(
            entry
            for entry in entries
            if TYPESCRIPT_RULES.kind(entry.rule) == "oxlint"
            or layer_entry(entry)
        )
    return FrozenList(
        entry
        for entry in entries
        if entry.rule == family and entry.whole_path()
    )


def globs(family: str, *, exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        entry.path for entry in audited_entries(family, exceptions=exceptions)
    )


class KnipIssue(TypedDict, extra_items=JsonValue):
    file: str


@final
@record
class KnipReport:
    issues: Sequence[KnipIssue]


def knip(
    reports: Sequence[Result[KnipReport, Malformed]], *, exceptions: Exceptions
) -> Result[Outcome, Malformed]:
    checked = collected(reports)
    if isinstance(checked, Err):
        return checked
    found = FrozenList(
        Finding(path=normalized(item.get("file")), rule=UNUSED, item=UNNAMED)
        for report in checked.value
        for item in report.issues
        if any(
            value
            for key, value in item.items()
            if key != "owners" and isinstance(value, list | tuple)
        )
    )
    return Ok(
        value=result(
            stale_exceptions(
                audited_entries(UNUSED, exceptions=exceptions), found=found
            )
        )
    )
