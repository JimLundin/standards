import re
from dataclasses import dataclass
from typing import Literal, TypedDict
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.core.exceptions import (
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    MUTATION,
    TYPESCRIPT_PURITY,
    UNUSED,
    ExceptionEntry,
    Issue,
    exceptions_in,
    kind,
    oxlint_rule,
)
from checks.core.schema import STRINGS, JsonValue
from checks.core.stale import Finding, stale_issues
from checks.core.typescript_layers import (
    CORE,
    IMPORT_RULE,
    LAYER_LINT_RULES,
    LAYER_MAP,
    Layer,
    within,
)
from checks.core.values import (
    Document,
    Inputs,
    Outcome,
    Request,
    Schema,
    accepted,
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


@dataclass(frozen=True, slots=True)
class Diagnostic:
    filename: str
    message: str
    code: str | None = None
    help: str | None = None


@dataclass(frozen=True, slots=True)
class LintReport:
    diagnostics: Sequence[Diagnostic]


LINT_REPORT: Schema[LintReport] = Schema("LintReport")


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
    diagnostics = accepted(
        inputs.records, LINT_REPORT, required(inputs.texts, report)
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


LINT_RULES: Schema[list[LintRule]] = Schema("list[LintRule]")


def lint_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    rule_list = option(arguments, "--untyped-rules=")
    return Request(
        FrozenList((
            EXCEPTIONS,
            *operands(arguments),
            *((rule_list,) if rule_list else ()),
        )),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            *(
                Document(report, LINT_REPORT)
                for report in operands(arguments)[::2]
            ),
            *((Document(rule_list, LINT_RULES),) if rule_list else ()),
        )),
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
        for rule in accepted(
            inputs.records, LINT_RULES, required(inputs.texts, rule_list)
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
    standard = FrozenList(entry for entry in entries if not layer_entry(entry))
    layer_entries = FrozenList(entry for entry in entries if layer_entry(entry))
    return result(
        stale_issues(standard, found, unchecked)
        + stale_issues(
            layer_entries,
            found + FrozenList(lint_findings(imported, layer_entries)),
            unchecked + unchecked_imports,
        )
    )


def layer_entry(entry: ExceptionEntry) -> bool:
    return (
        oxlint_rule(entry.rule) in LAYER_LINT_RULES
        or kind("typescript", entry.rule) == "purity"
    )


def audited_entries(family: str, inputs: Inputs) -> FrozenList[ExceptionEntry]:
    entries = exceptions_in(inputs).entries
    if family == "lint":
        return FrozenList(
            entry
            for entry in entries
            if kind("typescript", entry.rule) == "oxlint" or layer_entry(entry)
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


KNIP_REPORT: Schema[KnipReport] = Schema("KnipReport")


def knip_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(
        FrozenList((EXCEPTIONS, *operands(arguments))),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            *(Document(report, KNIP_REPORT) for report in arguments),
        )),
    )


def knip(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    found = FrozenList(
        Finding(normalized(item.get("file")), UNUSED)
        for report in arguments
        for item in accepted(
            inputs.records, KNIP_REPORT, required(inputs.texts, report)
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


MUTATION_REPORT: Schema[MutationReport] = Schema("stryker MutationReport")


def mutation_scope(paths: Sequence[str], cwd: str) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        normalized(path).removeprefix(f"{normalized(cwd)}/") for path in paths
    )


def mutation_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    report, scope, *layer_maps = operands(arguments)
    return Request(
        FrozenList((EXCEPTIONS, *operands(arguments))),
        documents=FrozenList((
            EXCEPTIONS_FILE,
            Document(report, MUTATION_REPORT),
            Document(scope, STRINGS),
            *(Document(layer_map, LAYER_MAP) for layer_map in layer_maps),
        )),
    )


def mutation(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    report, scope, *layer_maps = operands(arguments)
    files = accepted(
        inputs.records, MUTATION_REPORT, required(inputs.texts, report)
    ).files
    checked = mutation_scope(
        accepted(inputs.records, STRINGS, required(inputs.texts, scope)),
        inputs.cwd,
    )
    candidates = options(arguments, "--file=") + FrozenList(
        item.get("path")
        for layer_map in layer_maps
        for item in accepted(
            inputs.records, LAYER_MAP, required(inputs.texts, layer_map)
        )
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
