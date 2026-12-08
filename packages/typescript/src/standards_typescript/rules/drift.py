import json
import re
from typing import TYPE_CHECKING

from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
)
from checks.base.values import Outcome, required, text
from checks.rules.repository.drift import (
    Configuration,
    Snapshot,
    drift,
    extra,
    intensity,
    missing,
    recorded,
    refusal,
)
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from standards_typescript.rules.catalog import TYPESCRIPT_RULES
from standards_typescript.rules.knip import config_of, config_wanted, refusals
from standards_typescript.rules.tool_config import (
    STRYKER_FIELDS,
    StrykerConfig,
    stryker_config_of,
)
from standards_typescript.rules.typescript_config import (
    OXLINT_INSPECTION,
    OXLINT_RANKS,
    OXLINT_SETTINGS,
    OxlintConfig,
    OxlintInspection,
    RuleSetting,
    Severity,
    TsConfig,
    oxlint_config_of,
    oxlint_inspection_of,
    rule_severity,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from checks.base.exceptions import Exceptions, Issue


VITEST_MODE_RUNS = re.compile(r"\b(\w+):\s*\{[^{}]*?\bruns:\s*(\d+)")

VITEST_CONFIGS_IN_ORDER_READ = FrozenList((
    "vitest.config.ts",
    "vite.config.ts",
))

PNPM_WORKSPACE = "pnpm-workspace.yaml"

TYPESCRIPT_FILES = FrozenList((
    "oxlint.config.ts",
    "tsconfig.json",
    "stryker.config.json",
    "knip.json",
    "knip.jsonc",
    "vitest.config.ts",
    "vite.config.ts",
))

PRINTED_PLUGIN_NAMES = FrozenOrderedDict({
    "jsx_a11y": "jsx-a11y",
    "react_perf": "react-perf",
})

REACT_HOOKS_RULES = FrozenOrderedSet(("rules-of-hooks", "exhaustive-deps"))

RESTRICTED = FrozenList(("no-restricted-globals", "no-restricted-imports"))

STANDARD_OXLINT = "#standards/oxlint"


def printed(configured: str) -> str:
    plugin, slash, name = configured.rpartition("/")
    if not slash:
        return f"eslint/{configured}"
    if plugin == "react" and name in REACT_HOOKS_RULES:
        return f"react-hooks/{name}"
    return f"{PRINTED_PLUGIN_NAMES.get(plugin, plugin)}/{name}"


def by_printed(rules: Mapping[str, RuleSetting]) -> Mapping[str, RuleSetting]:
    return FrozenOrderedDict(
        (printed(rule), value) for rule, value in rules.items()
    )


def severity_of(value: RuleSetting | None) -> Severity:
    return rule_severity(value) or "off"


def weaker(
    path: str,
    key: str,
    standard: Mapping[str, RuleSetting],
    project: Mapping[str, RuleSetting],
) -> Iterator[Issue]:
    for name, value in standard.items():
        wanted, actual = severity_of(value), severity_of(project.get(name))
        if required(OXLINT_RANKS, actual) < required(OXLINT_RANKS, wanted):
            label = f"{key}.{name}"
            yield drift(
                path,
                label,
                f"{label} is `{actual}`, weaker than `{wanted}`",
                f"set it to `{wanted}`",
            )


def js_plugins(config: OxlintConfig) -> FrozenList[str]:
    return FrozenList(
        name
        for plugin in config.js_plugins
        if (name := plugin if isinstance(plugin, str) else plugin.name)
    )


def option_names(option: JsonValue) -> Iterator[str]:
    if isinstance(option, str):
        yield option
    elif isinstance(option, dict):
        if isinstance(name := option.get("name"), str):
            yield name
        if isinstance(paths := option.get("paths"), list):
            yield from (name for path in paths for name in option_names(path))


def restricted(value: RuleSetting | None) -> FrozenList[str]:
    options = value[1:] if isinstance(value, list) else []
    return FrozenList(
        name for option in options for name in option_names(option)
    )


def oxlint_overrides(
    config: OxlintConfig,
) -> FrozenOrderedSet[tuple[str, str, Severity]]:
    return FrozenOrderedSet(
        (",".join(override.files), rule, severity_of(value))
        for override in config.overrides
        for rule, value in override.rules.items()
    )


def oxlint_drift(
    standard: OxlintConfig, project: OxlintConfig
) -> Iterator[Issue]:
    path = "oxlint.config.ts"
    yield from weaker(
        path, "categories", standard.categories, project.categories
    )
    wanted, actual = standard.rules, project.rules
    yield from weaker(path, "rules", by_printed(wanted), by_printed(actual))
    yield from missing(
        path, "jsPlugins", js_plugins(standard), js_plugins(project)
    )
    for rule in RESTRICTED:
        yield from missing(
            path,
            f"rules.{printed(rule)}",
            restricted(wanted.get(rule)),
            restricted(actual.get(rule)),
        )
    standard_overrides = oxlint_overrides(standard)
    yield from (
        drift(
            path,
            f"overrides.{files}.{printed(rule)}",
            f"override for {files} sets {printed(rule)} to `{setting}`",
            f"remove {printed(rule)} from that override",
        )
        for files, rule, setting in oxlint_overrides(project)
        if (files, rule, setting) not in standard_overrides
        and required(OXLINT_RANKS, setting)
        < required(OXLINT_RANKS, severity_of(wanted.get(rule)))
    )
    options = project.options
    yield from (
        drift(
            path,
            f"options.{name}",
            (
                f"options.{name} is `{json.dumps(options.get(name))}`,"
                f" not `{json.dumps(value)}`"
            ),
            f"set it to `{json.dumps(value)}`",
        )
        for name, value in standard.options.items()
        if options.get(name) != value
    )
    yield from extra(
        path,
        "ignorePatterns",
        project.ignore_patterns,
        standard.ignore_patterns,
    )


def oxlint_inspection_drift(
    path: str, standard_path: str, inspection: OxlintInspection | Malformed
) -> Iterator[Issue]:
    inspected = oxlint_inspection_of(inspection, path, standard_path)
    if not inspected.extends_standard:
        yield drift(
            path,
            "extends",
            f"{path} doesn't extend the standard's",
            f"import it from `{STANDARD_OXLINT}` and list it in `extends`",
        )


def typescript_oxlint_drift(snapshot: Snapshot) -> Iterator[Issue]:
    path = "oxlint.config.ts"
    if path not in snapshot.project:
        return
    standard_path = f"{CONFIG}/{path}"
    if inspection := snapshot.resolved.get(f"{path}#inspection"):
        yield from oxlint_inspection_drift(
            path,
            standard_path,
            accepted(snapshot.records, OXLINT_INSPECTION, inspection),
        )
    resolved = snapshot.resolved.get(path)
    if resolved is not None:
        standard = snapshot.resolved.get(standard_path)
        yield from oxlint_drift(
            oxlint_config_of(
                accepted(snapshot.records, OXLINT_SETTINGS, standard),
                standard_path,
            )
            if standard is not None
            else OxlintConfig(),
            oxlint_config_of(
                accepted(snapshot.records, OXLINT_SETTINGS, resolved), path
            ),
        )


def vitest_runs(source: str) -> FrozenOrderedDict[str, int]:
    return FrozenOrderedDict(
        (match.group(1), int(match.group(2)))
        for match in VITEST_MODE_RUNS.finditer(source)
    )


def stryker_drift(
    standard: StrykerConfig, project: StrykerConfig
) -> Iterator[Issue]:
    path = "stryker.config.json"
    wanted, actual = standard.threshold, project.threshold
    if wanted is not None and (actual is None or actual < wanted):
        yield drift(
            path,
            "thresholds.break",
            f"thresholds.break is below {wanted}",
            f"set it to at least {wanted}",
        )
    yield from extra(
        path,
        "mutate",
        FrozenList(glob for glob in project.mutate if glob.startswith("!")),
        standard.mutate,
    )


TSCONFIG: Schema[TsConfig] = Schema("TsConfig", "jsonc")

OXLINT = "oxlint.config.ts"

CONFIG = "packages/typescript/config"

TSCONFIG_BASE = f"{CONFIG}/tsconfig.base.json"

STRYKER = "stryker.config.json"

STRYKER_STANDARD = f"{CONFIG}/{STRYKER}"


def compiler_options(
    source: str | None, records: Records
) -> Mapping[str, JsonValue]:
    if source is None:
        return FrozenOrderedDict()
    return accepted(records, TSCONFIG, source).compiler_options


def typescript_wanted(snapshot: Snapshot) -> FrozenList[Wanted]:
    sources: FrozenList[tuple[Schema[object], str | None]] = FrozenList((
        (OXLINT_INSPECTION, snapshot.resolved.get(f"{OXLINT}#inspection")),
        (OXLINT_SETTINGS, snapshot.resolved.get(OXLINT)),
        (OXLINT_SETTINGS, snapshot.resolved.get(f"{CONFIG}/{OXLINT}")),
        (TSCONFIG, snapshot.project.get("tsconfig.json")),
        (TSCONFIG, snapshot.standards.get(TSCONFIG_BASE)),
        (STRYKER_FIELDS, snapshot.project.get(STRYKER)),
        (STRYKER_FIELDS, snapshot.standards.get(STRYKER_STANDARD)),
    ))
    return FrozenList(
        Wanted(schema, source)
        for schema, source in sources
        if source is not None
    ) + config_wanted(snapshot.project, snapshot.records)


def typescript_drift(snapshot: Snapshot) -> Iterator[Issue]:
    folder = f"{CONFIG}/"
    yield from typescript_oxlint_drift(snapshot)
    compiler = "compilerOptions"
    options = compiler_options(
        snapshot.project.get("tsconfig.json"), snapshot.records
    )
    base = compiler_options(
        snapshot.standards.get(TSCONFIG_BASE), snapshot.records
    )
    switches = FrozenOrderedSet((
        "strict",
        *(key for key, value in base.items() if isinstance(value, bool)),
    ))
    for switch in switches:
        if switch in options and not isinstance(options.get(switch), bool):
            message = f"tsconfig.json: {compiler}.{switch} must be a boolean"
            raise InvalidInputError(message)
    switched_off = FrozenList(
        name
        for name, value in base.items()
        if value is True and options.get(name) is False
    )
    if options.get("strict") is False and "strict" not in switched_off:
        switched_off = FrozenList(("strict", *switched_off))
    yield from (
        drift(
            "tsconfig.json",
            f"{compiler}.{name}",
            f"{compiler}.{name} is false",
            "set it to true",
        )
        for name in switched_off
    )
    stryker = snapshot.project.get(STRYKER)
    if stryker is not None:
        yield from stryker_drift(
            stryker_config_of(
                recorded(
                    snapshot,
                    STRYKER_FIELDS,
                    snapshot.standards.get(STRYKER_STANDARD),
                )
            ),
            stryker_config_of(recorded(snapshot, STRYKER_FIELDS, stryker)),
        )
    vitest = next(
        (
            path
            for path in VITEST_CONFIGS_IN_ORDER_READ
            if path in snapshot.project
        ),
        None,
    )

    if vitest is not None:
        yield from intensity(
            vitest,
            "arbitrary",
            "runs",
            vitest_runs(text(snapshot.standards, f"{folder}vitest.config.ts")),
            vitest_runs(text(snapshot.project, vitest)),
        )
    knip = config_of(snapshot.project, snapshot.records)
    yield from (
        refusal(
            knip.path,
            (
                f"{found.where} {found.problem} `{found.pattern}`,"
                " which takes files out of the dead-code checks"
            ),
            (
                f"{found.fix}, or, if they must stay out, an `unused`"
                " exception for them with its reason"
            ),
        )
        for found in refusals(knip.table, snapshot.files)
    )
    if PNPM_WORKSPACE in snapshot.files:
        yield refusal(
            PNPM_WORKSPACE,
            (
                "declares pnpm workspaces, which knip reads in place of"
                " package.json's, though the standard is npm-only"
            ),
            "remove it, and list the workspaces in package.json",
        )


TYPESCRIPT = Configuration(
    FrozenList((".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs")),
    TYPESCRIPT_FILES,
    FrozenList((
        f"{CONFIG}/oxlint.config.ts",
        TSCONFIG_BASE,
        STRYKER_STANDARD,
        f"{CONFIG}/vitest.config.ts",
    )),
    TYPESCRIPT_RULES,
)


def oxlint_validate(
    inspection: OxlintInspection | Malformed, exceptions: Exceptions
) -> Outcome:
    issues = oxlint_inspection_drift(
        "oxlint.config.ts", f"{CONFIG}/oxlint.config.ts", inspection
    )
    lines = FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in issues
        if not exceptions.covers(issue.rule, issue.path)
    )
    return Outcome(lines, int(bool(lines)))
