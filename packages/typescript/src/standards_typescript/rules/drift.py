from json import dumps
from re import compile as regex
from typing import Final, assert_never, final
lazy from collections.abc import Iterator, Mapping

from checks.base.schema import (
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
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result, bound, mapped
lazy from checks.base.exceptions import Exceptions, Issue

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
    UnknownSeverity,
    oxlint_config_of,
    oxlint_inspection_of,
    rule_severity,
)

VITEST_MODE_RUNS: Final = regex(r"\b(\w+):\s*\{[^{}]*?\bruns:\s*(\d+)")

VITEST_CONFIGS_IN_ORDER_READ: Final = FrozenList((
    "vitest.config.ts",
    "vite.config.ts",
))

PNPM_WORKSPACE: Final = "pnpm-workspace.yaml"

TYPESCRIPT_FILES: Final = FrozenList((
    "oxlint.config.ts",
    "tsconfig.json",
    "stryker.config.json",
    "knip.json",
    "knip.jsonc",
    "vitest.config.ts",
    "vite.config.ts",
))

PRINTED_PLUGIN_NAMES: Final = FrozenOrderedDict({
    "jsx_a11y": "jsx-a11y",
    "react_perf": "react-perf",
})

REACT_HOOKS_RULES: Final = FrozenOrderedSet((
    "rules-of-hooks",
    "exhaustive-deps",
))

RESTRICTED: Final = FrozenList((
    "no-restricted-globals",
    "no-restricted-imports",
))

STANDARD_OXLINT: Final = "#standards/oxlint"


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
    *,
    key: str,
    standard: Mapping[str, RuleSetting],
    project: Mapping[str, RuleSetting],
) -> Iterator[Issue]:
    for name, value in standard.items():
        wanted, actual = severity_of(value), severity_of(project.get(name))
        if required(OXLINT_RANKS, key=actual) >= required(
            OXLINT_RANKS, key=wanted
        ):
            continue
        label = f"{key}.{name}"
        yield drift(
            path,
            key=label,
            problem=f"{label} is `{actual}`, weaker than `{wanted}`",
            fix=f"set it to `{wanted}`",
        )


def option_names(option: JsonValue) -> Iterator[str]:
    match option:
        case str():
            yield option
        case Mapping():
            if isinstance(name := option.get("name"), str):
                yield name
            if isinstance(paths := option.get("paths"), list | tuple):
                yield from (
                    name for path in paths for name in option_names(path)
                )
        case _:
            pass


def restricted(value: RuleSetting | None) -> FrozenList[str]:
    options = value[1:] if isinstance(value, list | tuple) else FrozenList()
    return FrozenList(
        name for option in options for name in option_names(option)
    )


@final
@record
class OxlintOverride:
    files: str
    rule: str
    setting: Severity


def oxlint_overrides(config: OxlintConfig) -> FrozenOrderedSet[OxlintOverride]:
    return FrozenOrderedSet(
        OxlintOverride(
            files=",".join(override.files),
            rule=rule,
            setting=severity_of(value),
        )
        for override in config.overrides
        for rule, value in override.rules.items()
    )


def oxlint_drift(
    standard: OxlintConfig, *, project: OxlintConfig
) -> Iterator[Issue]:
    path = "oxlint.config.ts"
    yield from weaker(
        path,
        key="categories",
        standard=standard.categories,
        project=project.categories,
    )
    wanted, actual = standard.rules, project.rules
    yield from weaker(
        path,
        key="rules",
        standard=by_printed(wanted),
        project=by_printed(actual),
    )
    for rule in RESTRICTED:
        yield from missing(
            path,
            key=f"rules.{printed(rule)}",
            standard=restricted(wanted.get(rule)),
            project=restricted(actual.get(rule)),
        )
    standard_overrides = oxlint_overrides(standard)
    yield from (
        drift(
            path,
            key=f"overrides.{found.files}.{printed(found.rule)}",
            problem=(
                f"override for {found.files} sets {printed(found.rule)} to"
                f" `{found.setting}`"
            ),
            fix=f"remove {printed(found.rule)} from that override",
        )
        for found in oxlint_overrides(project)
        if found not in standard_overrides
        and required(OXLINT_RANKS, key=found.setting)
        < required(OXLINT_RANKS, key=severity_of(wanted.get(found.rule)))
    )
    options = project.options
    yield from (
        drift(
            path,
            key=f"options.{name}",
            problem=(
                f"options.{name} is `{dumps(options.get(name))}`, not `{dumps(value)}`"
            ),
            fix=f"set it to `{dumps(value)}`",
        )
        for name, value in standard.options.items()
        if options.get(name) != value
    )
    yield from extra(
        path,
        key="ignorePatterns",
        project=project.ignore_patterns,
        standard=standard.ignore_patterns,
    )


def oxlint_inspection_drift(
    path: str, *, standard_path: str, inspection: OxlintInspection | Malformed
) -> Iterator[Issue]:
    match oxlint_inspection_of(
        inspection, path=path, standard_path=standard_path
    ):
        case Ok(value=inspected) if not inspected.extends_standard:
            yield drift(
                path,
                key="extends",
                problem=f"{path} doesn't extend the standard's",
                fix=(
                    f"import it from `{STANDARD_OXLINT}` and list it in `extends`"
                ),
            )
        case Err(error=unknown):
            yield severity_refusal(unknown)
        case _:
            return


def severity_refusal(unknown: UnknownSeverity) -> Issue:
    return refusal(
        unknown.path,
        problem=unknown.problem,
        fix=f"set it to one of {', '.join(OXLINT_RANKS)}",
    )


def typescript_oxlint_drift(snapshot: Snapshot) -> Iterator[Issue]:
    path = "oxlint.config.ts"
    if path not in snapshot.project:
        return
    standard_path = f"{CONFIG}/{path}"
    if inspection := snapshot.resolved.get(f"{path}#inspection"):
        yield from oxlint_inspection_drift(
            path,
            standard_path=standard_path,
            inspection=accepted(
                snapshot.records, schema=OXLINT_INSPECTION, source=inspection
            ),
        )
    match snapshot.resolved.get(path):
        case None:
            return
        case resolved:
            standard = snapshot.resolved.get(standard_path)
            yield from held_oxlint_drift(
                oxlint_config_of(
                    accepted(
                        snapshot.records,
                        schema=OXLINT_SETTINGS,
                        source=standard,
                    ),
                    path=standard_path,
                )
                if standard is not None
                else Ok(value=OxlintConfig()),
                project=oxlint_config_of(
                    accepted(
                        snapshot.records,
                        schema=OXLINT_SETTINGS,
                        source=resolved,
                    ),
                    path=path,
                ),
            )


def held_oxlint_drift(
    standard: Result[OxlintConfig, UnknownSeverity],
    *,
    project: Result[OxlintConfig, UnknownSeverity],
) -> Iterator[Issue]:
    match found := bound(
        standard,
        then=lambda held: mapped(project, change=lambda own: (held, own)),
    ):
        case Ok(value=(held, own)):
            yield from oxlint_drift(held, project=own)
        case Err(error=unknown):
            yield severity_refusal(unknown)
        case _:
            assert_never(found)


def vitest_runs(source: str) -> FrozenOrderedDict[str, int]:
    return FrozenOrderedDict(
        (match.group(1), int(match.group(2)))
        for match in VITEST_MODE_RUNS.finditer(source)
    )


def stryker_drift(
    standard: StrykerConfig, *, project: StrykerConfig
) -> Iterator[Issue]:
    yield from extra(
        "stryker.config.json",
        key="mutate",
        project=FrozenList(
            glob for glob in project.mutate if glob.startswith("!")
        ),
        standard=standard.mutate,
    )


TSCONFIG: Final[Schema[TsConfig]] = Schema(name="TsConfig", form="jsonc")

OXLINT: Final = "oxlint.config.ts"

CONFIG: Final = "packages/typescript/config"

TSCONFIG_BASE: Final = f"{CONFIG}/tsconfig.base.json"

STRYKER: Final = "stryker.config.json"

STRYKER_STANDARD: Final = f"{CONFIG}/{STRYKER}"


def compiler_options(
    source: str | None, *, records: Records
) -> Mapping[str, JsonValue]:
    if source is None:
        return FrozenOrderedDict()
    return accepted(records, schema=TSCONFIG, source=source).compiler_options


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
        Wanted(schema=schema, text=source)
        for schema, source in sources
        if source is not None
    ) + config_wanted(snapshot.project, records=snapshot.records)


def tsconfig_drift(snapshot: Snapshot) -> Iterator[Issue]:
    compiler = "compilerOptions"
    options = compiler_options(
        snapshot.project.get("tsconfig.json"), records=snapshot.records
    )
    base = compiler_options(
        snapshot.standards.get(TSCONFIG_BASE), records=snapshot.records
    )
    match checked := switched(options, base=base):
        case Ok(value=held):
            yield from switched_off_drift(held, base=base)
        case Err(error=unswitched):
            yield refusal(
                "tsconfig.json",
                problem=f"{compiler}.{unswitched.switch} must be a boolean",
                fix="set it to true or false",
            )
        case _:
            assert_never(checked)


@final
@record
class NonBooleanSwitch:
    switch: str


def switched(
    options: Mapping[str, JsonValue], *, base: Mapping[str, JsonValue]
) -> Result[Mapping[str, JsonValue], NonBooleanSwitch]:
    switches = FrozenOrderedSet((
        "strict",
        *(key for key, value in base.items() if isinstance(value, bool)),
    ))
    wrong = next(
        (
            switch
            for switch in switches
            if switch in options and not isinstance(options.get(switch), bool)
        ),
        None,
    )
    if wrong is None:
        return Ok(value=options)
    return Err(error=NonBooleanSwitch(switch=wrong))


def switched_off_drift(
    options: Mapping[str, JsonValue], *, base: Mapping[str, JsonValue]
) -> Iterator[Issue]:
    compiler = "compilerOptions"
    turned_off = FrozenList(
        name
        for name, value in base.items()
        if value is True and options.get(name) is False
    )
    switched_off = (
        FrozenList(("strict", *turned_off))
        if options.get("strict") is False and "strict" not in turned_off
        else turned_off
    )
    yield from (
        drift(
            "tsconfig.json",
            key=f"{compiler}.{name}",
            problem=f"{compiler}.{name} is false",
            fix="set it to true",
        )
        for name in switched_off
    )


def dead_code_drift(snapshot: Snapshot) -> Iterator[Issue]:
    knip = config_of(snapshot.project, records=snapshot.records)
    yield from (
        refusal(
            knip.path,
            problem=(
                f"{found.where} {found.problem} `{found.pattern}`,"
                " which takes files out of the dead-code checks"
            ),
            fix=(
                f"{found.fix}, or, if they must stay out, an `unused`"
                " exception for them with its reason"
            ),
        )
        for found in refusals(knip.table, files=snapshot.files)
    )
    if PNPM_WORKSPACE in snapshot.files:
        yield refusal(
            PNPM_WORKSPACE,
            problem=(
                "declares pnpm workspaces, which knip reads in place of"
                " package.json's, though the standard is npm-only"
            ),
            fix="remove it, and list the workspaces in package.json",
        )


def typescript_drift(snapshot: Snapshot) -> Iterator[Issue]:
    folder = f"{CONFIG}/"
    yield from typescript_oxlint_drift(snapshot)
    yield from tsconfig_drift(snapshot)
    stryker = snapshot.project.get(STRYKER)
    if stryker is not None:
        yield from stryker_drift(
            stryker_config_of(
                recorded(
                    snapshot,
                    schema=STRYKER_FIELDS,
                    source=snapshot.standards.get(STRYKER_STANDARD),
                )
            ),
            project=stryker_config_of(
                recorded(snapshot, schema=STRYKER_FIELDS, source=stryker)
            ),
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
            key="arbitrary",
            setting="runs",
            standard=vitest_runs(
                text(snapshot.standards, path=f"{folder}vitest.config.ts")
            ),
            project=vitest_runs(text(snapshot.project, path=vitest)),
        )
    yield from dead_code_drift(snapshot)


TYPESCRIPT: Final = Configuration(
    extensions=FrozenList((
        ".ts",
        ".tsx",
        ".mts",
        ".cts",
        ".js",
        ".jsx",
        ".mjs",
    )),
    project=TYPESCRIPT_FILES,
    standards=FrozenList((
        f"{CONFIG}/oxlint.config.ts",
        TSCONFIG_BASE,
        STRYKER_STANDARD,
        f"{CONFIG}/vitest.config.ts",
    )),
    rules=TYPESCRIPT_RULES,
    rule_folder=f"{CONFIG}/rules/rules",
)


def oxlint_validate(
    inspection: OxlintInspection | Malformed, *, exceptions: Exceptions
) -> Outcome:
    issues = oxlint_inspection_drift(
        "oxlint.config.ts",
        standard_path=f"{CONFIG}/oxlint.config.ts",
        inspection=inspection,
    )
    lines = FrozenList(
        f"{issue.path}: {issue.message}"
        for issue in issues
        if not exceptions.covers(issue.rule, path=issue.path)
    )
    return Outcome(lines=lines, status=int(bool(lines)))
