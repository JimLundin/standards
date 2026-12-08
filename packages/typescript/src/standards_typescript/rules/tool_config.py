import json
from dataclasses import dataclass, field, replace
from typing import Literal, TypedDict
from urllib.parse import quote
lazy from collections.abc import Mapping, Sequence

from checks.base.exceptions import MUTATION, ExceptionEntry, Exceptions
from checks.base.schema import (
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    valid,
)
from checks.base.values import Outcome, absolute, text
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.package_json import Manifests

from standards_typescript.rules import typescript_entry, typescript_layers
from standards_typescript.rules.catalog import oxlint_rule
from standards_typescript.rules.typescript_layers import Mapped
from standards_typescript.rules.typescript_measure import (
    entries,
    records,
    wanted,
)
from standards_typescript.rules.typescript_mutation import INCREMENTAL

OXLINT_CONFIG = "node_modules/.cache/standards/oxlint.config.mjs"

OXLINT_AUDIT = "node_modules/.cache/standards/oxlint.audit.mjs"

OXLINT_AUDIT_IMPORTS = "node_modules/.cache/standards/oxlint.audit-imports.mjs"

OXLINT_IMPORTS = "node_modules/.cache/standards/oxlint.imports.mjs"


def oxlint_override(entry: ExceptionEntry) -> str:
    rule = oxlint_rule(entry.rule)
    if not rule:
        return ""
    files, key = json.dumps([entry.path]), json.dumps(rule)

    return f'\t\t{{ files: {files}, rules: {{ {key}: "off" }} }},\n'


def file_url(path: str) -> str:
    if path.startswith("/"):
        return f"file://{quote(path)}"
    drive, colon, rest = path.partition(":")
    return f"file:///{drive}{colon}{quote(rest)}"


def oxlint_inspection(path: str, shared: str, imports: str) -> Outcome:
    folder, _, _ = shared.rpartition("/")
    helper = file_url(f"{folder}/oxlint-inspection.config.mjs")
    source = (
        f"{imports}import {{ inspectConfig }} from {json.dumps(helper)};\n\n"
        f"inspectConfig({json.dumps(path)}, config, standard);\n"
        "export default config;\n"
    )
    wrapper = f"{path}.mjs"
    return Outcome(
        FrozenList((wrapper,)), writes=FrozenOrderedDict({wrapper: source})
    )


def oxlint_layer_config(
    imports: str, layer_rules: str, exceptions: Exceptions
) -> str:
    excepted = "".join(
        oxlint_override(entry)
        for entry in exceptions.entries
        if oxlint_rule(entry.rule) in typescript_layers.LAYER_LINT_RULES
    )
    return (
        f"{imports}\n"
        "export default {\n"
        '\tcategories: { correctness: "off" },\n'
        "\tignorePatterns: config.ignorePatterns,\n"
        "\toptions: { respectEslintDisableDirectives: "
        "config.options?.respectEslintDisableDirectives "
        "?? standard.options?.respectEslintDisableDirectives },\n"
        f"\toverrides: [\n{layer_rules}{excepted}\t],\n"
        "};\n"
    )


@dataclass(frozen=True, slots=True)
class OxlintSetup:
    config: str
    cwd: str
    standard: str = ""
    files: FrozenList[str] = field(default_factory=FrozenList)
    mounts: str = ""
    untyped: bool = False

    def imports(self) -> str:
        config = json.dumps(file_url(absolute(self.config, self.cwd)))
        shared = json.dumps(file_url(self.shared()))
        return f"import config from {config};\nimport standard from {shared};\n"

    def shared(self) -> str:
        return absolute(self.standard or self.config, self.cwd)


def oxlint_paths(setup: OxlintSetup) -> FrozenList[str]:
    return FrozenList((
        *((setup.mounts,) if setup.mounts else ()),
        *typescript_layers.manifests(setup.files),
        *setup.files,
    ))


def oxlint_inspected(setup: OxlintSetup, inspection: str) -> Outcome:
    return oxlint_inspection(inspection, setup.shared(), setup.imports())


@dataclass(frozen=True, slots=True)
class OxlintRead:
    texts: Mapping[str, str]
    manifests: Manifests
    measured: Records


def oxlint_wanted(
    setup: OxlintSetup, texts: Mapping[str, str]
) -> FrozenList[Wanted]:
    return wanted(text(texts, setup.mounts))


def oxlint_config(
    setup: OxlintSetup,
    read: OxlintRead,
    exceptions: Exceptions,
    *,
    audit: bool = False,
) -> Outcome:
    texts = read.texts
    imports = setup.imports()
    options = (
        "\toptions: { ...standard.options, ...config.options,"
        + (" typeAware: false," if setup.untyped else "")
        + ' reportUnusedDisableDirectives: "error" },\n'
    )
    if audit:
        exceptions = replace(exceptions, entries=FrozenList())
    placed = typescript_layers.placed(setup.files, read.manifests)
    if issues := typescript_layers.layer_issues(placed.unknown):
        return Outcome(issues, 1)
    mounts = typescript_entry.mounts(
        entries(records(text(texts, setup.mounts), read.measured))
    )
    overrides = typescript_layers.ui_hooks(placed.placements) + "".join(
        oxlint_override(entry) for entry in exceptions.entries
    )
    source = (
        f"{imports}\n"
        "export default {\n"
        "\t...config,\n"
        f"{options}"
        f"\toverrides: [\n\t\t...(config.overrides ?? []),\n{overrides}\t],\n"
        "};\n"
    )
    configs = FrozenOrderedDict({
        OXLINT_AUDIT if audit else OXLINT_CONFIG: source
    })
    layer = typescript_layers.import_overrides(
        placed.placements, exceptions, texts
    ) + typescript_layers.ui_overrides(placed.placements, mounts)
    if layer:
        configs |= {
            (OXLINT_AUDIT_IMPORTS if audit else OXLINT_IMPORTS): (
                oxlint_layer_config(imports, layer, exceptions)
            )
        }
    return Outcome(FrozenList(configs), writes=configs)


StrykerThresholds = TypedDict(
    "StrykerThresholds",
    {"break": int | float},
    total=False,
    extra_items=JsonValue,
)


class StrykerFields(TypedDict, total=False, extra_items=JsonValue):
    mutate: Sequence[str]
    vitest: Mapping[str, JsonValue]
    thresholds: StrykerThresholds


@dataclass(frozen=True, slots=True)
class StrykerConfig:
    fields: StrykerFields
    mutate: FrozenList[str]
    vitest: Mapping[str, JsonValue]
    threshold: int | float | None


type LayerMaps = Mapping[str, Sequence[Mapped] | Malformed]

STRYKER_FIELDS: Schema[StrykerFields] = Schema("StrykerFields")


def stryker_config_of(
    document: StrykerFields | Malformed | None,
    *,
    path: str = "stryker.config.json",
) -> StrykerConfig:
    fields = valid(document, path) if document is not None else StrykerFields()
    thresholds = fields.get("thresholds", {})
    return StrykerConfig(
        fields,
        FrozenList(fields.get("mutate", ())),
        fields.get("vitest", {}),
        thresholds.get("break"),
    )


def mutation_exclusions(
    exceptions: Exceptions, layer_maps: LayerMaps, *, audit: bool
) -> FrozenList[str]:
    outer_files = (
        file
        for path, source in layer_maps.items()
        for file in typescript_layers.outer_files(source, path)
    )
    excepted = () if audit else exceptions.paths(MUTATION)
    return FrozenList(f"!{glob}" for glob in (*excepted, *outer_files))


STRYKER_JS_CONFIG = "node_modules/.cache/standards/stryker.config.mjs"

STRYKER_AUDIT_CONFIG = "node_modules/.cache/standards/stryker.audit.mjs"


def stryker_report(report: str) -> str:
    reporters = "config?.reporters ?? schema.properties.reporters.default"
    return ", " + ", ".join((
        f'reporters: [...new Set([...({reporters}), "json"])]',
        f"jsonReporter: {{ fileName: {json.dumps(report)} }}",
        f"incrementalFile: {json.dumps(INCREMENTAL)}",
    ))


def stryker_audit(report: str) -> str:
    return ", " + ", ".join((
        'reporters: ["json", "standards-mutation-scope"]',
        'appendPlugins: [...(config?.appendPlugins ?? []), "./node_modules/.cache/standards/stryker-scope.config.mjs"]',
        "thresholds: { ...config?.thresholds, break: null }",
        f"jsonReporter: {{ fileName: {json.dumps(report)} }}",
        "incremental: false",
    ))


def stryker_wrapper(
    setup: StrykerSetup,
    excluded: Sequence[str],
    report: tuple[Literal["audit", "report"], str],
) -> Outcome:
    json_config = setup.config.endswith(".json")
    config = json.dumps(file_url(absolute(setup.config, setup.cwd)))
    import_attributes = ' with { type: "json" }' if json_config else ""
    configured = (
        (f"configFile: {json.dumps(setup.vitest)}",)
        if json_config and setup.vitest
        else ()
    )
    partial = ("related: false",) if setup.skipped else ()
    options = (*configured, *partial)
    vitest_options = f"{{ ...config.vitest, {', '.join(options)} }}"
    vitest = (
        f', ...(config?.testRunner === "vitest" ? {{ vitest: {vitest_options} }} : {{}})'
        if options
        else ""
    )
    kind, report_path = report
    audit = (
        stryker_audit(report_path)
        if kind == "audit"
        else stryker_report(report_path)
    )
    written = STRYKER_AUDIT_CONFIG if kind == "audit" else STRYKER_JS_CONFIG
    source = (
        f"import config from {config}{import_attributes};\n"
        'import schema from "../../@stryker-mutator/core/schema/stryker-schema.json"'
        ' with { type: "json" };\n'
        "const configured = config?.mutate;\n"
        "const mutate = configured === undefined ? schema.properties.mutate.default : configured;\n"
        'export default (config === null || typeof config === "object") && Array.isArray(mutate)\n'
        f"  ? {{ ...config, mutate: [...mutate, ...{json.dumps(excluded)}]{vitest}{audit} }}\n"
        "  : config;\n"
    )
    return Outcome(
        FrozenList((written,)), writes=FrozenOrderedDict({written: source})
    )


@dataclass(frozen=True, slots=True)
class StrykerSetup:
    config: str
    vitest: str
    cwd: str
    layer_maps: LayerMaps = field(
        default_factory=FrozenOrderedDict[str, "Sequence[Mapped] | Malformed"]
    )
    skipped: Sequence[str] = ()


def stryker_config(
    setup: StrykerSetup,
    report: tuple[Literal["audit", "report"], str],
    exceptions: Exceptions,
) -> Outcome:
    kind, _ = report
    excluded = mutation_exclusions(
        exceptions, setup.layer_maps, audit=kind == "audit"
    )
    return stryker_wrapper(
        setup, (*excluded, *(f"!{path}" for path in setup.skipped)), report
    )
