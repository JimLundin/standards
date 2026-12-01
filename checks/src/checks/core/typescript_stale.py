import re
from dataclasses import dataclass
from typing import Literal, TypedDict
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered import FrozenList, FrozenOrderedSet

from checks.core.decoding import JsonValue, decode_json
from checks.core.exceptions import (
    EXCEPTIONS,
    MUTATION,
    TYPESCRIPT_PURITY,
    UNUSED,
    ExceptionEntry,
    Issue,
    exceptions_in,
    kind,
)
from checks.core.stale import Finding, stale_issues
from checks.core.typescript_layers import (
    CORE,
    IMPORT_RULE,
    Layer,
    Mapped,
    within,
)
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    normalized,
    operands,
    option,
    options,
    required,
    summarized,
)

RULE = re.compile(r"([^()]+)\(([^()]+)\)")
IMPORT = re.compile(r"(?: from )?'([^']+)' (?:import is|is) restricted")
RESTRICTED = f"lint/eslint/{IMPORT_RULE}"
MUTATE_SCOPE = re.compile(
    r"Files to mutate: (\[\n(?:[ \t][^\n]*\n)*\]|\[[^\n]*\])"
)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    filename: str
    message: str
    code: str | None = None
    help: str | None = None


@dataclass(frozen=True, slots=True)
class LintReport:
    diagnostics: Sequence[Diagnostic]


def result(issues: Sequence[Issue]) -> Outcome:
    if not issues:
        return Outcome()
    return summarized(
        FrozenList(f"{issue.path}: {issue.message}" for issue in issues)
    )


def lint_findings(
    diagnostics: Sequence[Diagnostic], entries: Sequence[ExceptionEntry]
) -> Iterator[Finding]:
    for item in diagnostics:
        path = normalized(item.filename)
        code = RULE.fullmatch(item.code or "")
        if code is None:
            continue
        plugin, name = code.groups()
        rule = f"lint/{plugin}/{name}"
        yield Finding(path, rule)
        if rule == RESTRICTED and item.help == CORE:
            yield from purity_findings(item.message, path, entries)


def purity_findings(
    message: str, path: str, entries: Sequence[ExceptionEntry]
) -> Iterator[Finding]:
    module = IMPORT.search(message)
    if module is None or module.group(1).startswith("."):
        return
    yield from (
        Finding(path, entry.rule)
        for entry in entries
        if (purity := TYPESCRIPT_PURITY.fullmatch(entry.rule))
        and within(module.group(1), purity.group(1))
    )


def lint_report(
    report: str, scope: str, files: Sequence[str], inputs: Inputs
) -> tuple[Sequence[Diagnostic], FrozenList[str]]:
    diagnostics = decode_json(
        required(inputs.texts, report), LintReport
    ).diagnostics
    checked = FrozenOrderedSet(
        normalized(path) for path in required(inputs.texts, scope).splitlines()
    )
    unchecked = FrozenList(
        path for path in files if path not in checked
    ) + FrozenList(
        normalized(item.filename) for item in diagnostics if not item.code
    )
    return diagnostics, unchecked


@dataclass(frozen=True, slots=True)
class LintRule:
    scope: str
    value: str
    type_aware: bool


def lint_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    rule_list = option(arguments, "--untyped-rules=")
    return Request(
        FrozenList((
            EXCEPTIONS,
            *operands(arguments),
            *((rule_list,) if rule_list else ()),
        ))
    )


def lint_entries(
    arguments: Sequence[str], inputs: Inputs
) -> FrozenList[ExceptionEntry]:
    entries = audited_entries("lint", inputs)
    rule_list = option(arguments, "--untyped-rules=")
    if not rule_list:
        return entries
    skipped = FrozenOrderedSet(
        f"lint/{rule.scope}/{rule.value}"
        for rule in decode_json(
            required(inputs.texts, rule_list), list[LintRule]
        )
        if rule.type_aware
    )
    return FrozenList(entry for entry in entries if entry.rule not in skipped)


def lint(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    main, main_scope, *imports = operands(arguments)
    files = options(arguments, "--file=")
    entries = lint_entries(arguments, inputs)
    diagnostics, unchecked = lint_report(main, main_scope, files, inputs)
    found = FrozenList(lint_findings(diagnostics, entries))
    if not imports:
        return result(stale_issues(entries, found, unchecked))
    import_report, import_scope = imports
    imported, unchecked_imports = lint_report(
        import_report, import_scope, files, inputs
    )
    standard = FrozenList(entry for entry in entries if not import_entry(entry))
    import_entries = FrozenList(
        entry for entry in entries if import_entry(entry)
    )
    return result(
        stale_issues(standard, found, unchecked)
        + stale_issues(
            import_entries,
            found + FrozenList(lint_findings(imported, import_entries)),
            unchecked + unchecked_imports,
        )
    )


def import_entry(entry: ExceptionEntry) -> bool:
    return (
        entry.rule == RESTRICTED or kind("typescript", entry.rule) == "purity"
    )


def audited_entries(family: str, inputs: Inputs) -> FrozenList[ExceptionEntry]:
    entries = exceptions_in(inputs).entries
    if family == "lint":
        return FrozenList(
            entry
            for entry in entries
            if kind("typescript", entry.rule) == "oxlint" or import_entry(entry)
        )
    return FrozenList(
        entry for entry in entries if entry.rule == family and not entry.names
    )


def globs(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    (family,) = arguments
    return Outcome(
        FrozenList(entry.path for entry in audited_entries(family, inputs))
    )


class KnipIssue(TypedDict, extra_items=JsonValue):
    file: str


@dataclass(frozen=True, slots=True)
class KnipReport:
    issues: Sequence[KnipIssue]


def knip(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    found = FrozenList(
        Finding(normalized(item.get("file")), UNUSED)
        for report in arguments
        for item in decode_json(
            required(inputs.texts, report), KnipReport
        ).issues
        if any(
            value
            for key, value in item.items()
            if key != "owners" and isinstance(value, list)
        )
    )
    return result(stale_issues(audited_entries(UNUSED, inputs), found))


@dataclass(frozen=True, slots=True)
class Mutant:
    status: Literal[
        "Pending",
        "Killed",
        "Timeout",
        "Survived",
        "NoCoverage",
        "RuntimeError",
        "CompileError",
        "Ignored",
    ]


@dataclass(frozen=True, slots=True)
class MutationFile:
    mutants: Sequence[Mutant]


@dataclass(frozen=True, slots=True)
class MutationReport:
    files: Mapping[str, MutationFile]


def mutation_scope(log: str, cwd: str) -> FrozenOrderedSet[str]:
    found = MUTATE_SCOPE.search(log)
    if found is None:
        return FrozenOrderedSet()
    return FrozenOrderedSet(
        normalized(path).removeprefix(f"{normalized(cwd)}/")
        for path in decode_json(found.group(1), list[str])
    )


def mutation(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    report, scope, *layer_maps = operands(arguments)
    files = decode_json(required(inputs.texts, report), MutationReport).files
    checked = mutation_scope(required(inputs.texts, scope), inputs.cwd)
    candidates = options(arguments, "--file=") + FrozenList(
        item.get("path")
        for layer_map in layer_maps
        for item in decode_json(required(inputs.texts, layer_map), list[Mapped])
        if item.get("layer") == Layer.CORE
    )
    unchecked = FrozenList(
        path for path in candidates if path not in checked
    ) + FrozenList(
        normalized(path)
        for path, info in files.items()
        if any(mutant.status == "Pending" for mutant in info.mutants)
    )
    found = FrozenList(
        Finding(normalized(path), MUTATION)
        for path, info in files.items()
        if any(
            mutant.status in {"Survived", "NoCoverage"}
            for mutant in info.mutants
        )
    )
    return result(
        stale_issues(audited_entries(MUTATION, inputs), found, unchecked)
    )
