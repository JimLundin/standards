import ast
import json
from dataclasses import dataclass, field, replace
from typing import Literal, TypedDict
from urllib.parse import quote
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import (
    EXCEPTIONS,
    FLAKY,
    MUTATION,
    UNUSED,
    ExceptionEntry,
    Exceptions,
    kind,
    mixed_unused,
    named,
    oxlint_rule,
)
from checks.base.schema import (
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    valid,
)
from checks.base.sides import collected, side_of, tests_of
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import (
    Outcome,
    absolute,
    listing,
    matches,
    posix,
    relative,
    required,
    text,
)
from checks.rules.python.pyproject import Pyproject, load_pyproject
from checks.rules.python.python_source import concluded, stale_found
from checks.rules.typescript import typescript_entry, typescript_layers
from checks.rules.typescript.typescript_layers import Mapped
from checks.rules.typescript.typescript_measure import entries, records, wanted
lazy from checks.base.package_json import Manifests
lazy from checks.base.sides import Side

TEST_IGNORES = FrozenList((
    "assert",
    "implicit-namespace-package",
    "magic-value-comparison",
))


def ruff_config(entries: Sequence[ExceptionEntry]) -> str:
    rules: FrozenOrderedDict[str, FrozenList[str]] = FrozenOrderedDict(
        (glob, TEST_IGNORES) for glob in tests_of("python")
    )
    for entry in entries:
        if kind("python", entry.rule) == "ruff":
            known = rules.get(entry.path, FrozenList())
            rules |= {entry.path: FrozenList((*known, entry.rule))}
    pairs = ", ".join(
        f"{json.dumps(path)} = {json.dumps(list(names))}"
        for path, names in rules.items()
    )
    return f"lint.extend-per-file-ignores = {{{pairs}}}"


class RuffFinding(TypedDict):
    code: str | None
    name: str | None
    filename: str


@dataclass(frozen=True, slots=True)
class RuffRun:
    files: str
    report: Sequence[RuffFinding] | Malformed
    cwd: str


def ruff_stale(
    ran: RuffRun, tracked: Sequence[str], exceptions: Exceptions
) -> Outcome:
    scanned = FrozenOrderedSet(
        relative(path, ran.cwd) for path in ran.files.splitlines()
    )
    found = valid(ran.report)
    invalid = FrozenOrderedSet(
        relative(item.get("filename"), ran.cwd)
        for item in found
        if item.get("code") in {None, "invalid-syntax"}
    )
    checked = FrozenList(path for path in scanned if path not in invalid)
    unchecked = FrozenList(
        path for path in (*tracked, *invalid) if path not in checked
    )
    selectors = FrozenOrderedSet(
        entry.rule
        for entry in exceptions.entries
        if kind("python", entry.rule) == "ruff"
    )
    evidence = FrozenList(
        ExceptionFinding(relative(item.get("filename"), ran.cwd), rule)
        for item in found
        if (code := item.get("code")) and code != "invalid-syntax"
        for rule in selectors
        if rule == "ALL" or rule == item.get("name") or code.startswith(rule)
    )
    stale = stale_found("ruff", checked, exceptions, evidence, unchecked)
    return concluded("ruff", (), stale) if stale else Outcome()


def basedpyright_config(
    path: str, pyproject: Pyproject | Malformed, extra_paths: Sequence[str]
) -> str:
    project = load_pyproject(pyproject, path=path)
    config = project.tool.basedpyright
    if config is None:
        message = f"{path}: missing tool.basedpyright"
        raise KeyError(message)
    return json.dumps({**config, "extraPaths": list(extra_paths)})


OXLINT_CONFIG = "node_modules/.cache/standards/oxlint.config.mjs"
OXLINT_AUDIT = "node_modules/.cache/standards/oxlint.audit.mjs"
OXLINT_AUDIT_IMPORTS = "node_modules/.cache/standards/oxlint.audit-imports.mjs"
OXLINT_IMPORTS = "node_modules/.cache/standards/oxlint.imports.mjs"
PYTEST_HOOKS = FrozenOrderedDict({
    "function": FrozenOrderedSet((
        "setup_module",
        "teardown_module",
        "setup_function",
        "teardown_function",
    )),
    "method": FrozenOrderedSet((
        "setup_class",
        "teardown_class",
        "setup_method",
        "teardown_method",
    )),
})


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
        exceptions = Exceptions(FrozenList(), FrozenList())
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


@dataclass(frozen=True, slots=True)
class Scope:
    name: str
    start: int
    header: int
    end: int


def scopes(text: str) -> FrozenList[Scope]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return FrozenList()
    return FrozenList(
        Scope(
            node.name,
            min(
                (decorator.lineno for decorator in node.decorator_list),
                default=node.lineno,
            ),
            node.lineno,
            node.end_lineno or node.lineno,
        )
        for node in ast.walk(tree)
        if isinstance(
            node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        )
    )


def qualified(found: Sequence[Scope], line: int, name: str) -> str:
    enclosing = sorted(
        (
            scope
            for scope in found
            if scope.start <= line <= scope.end
            and not (scope.name == name and line <= scope.header)
        ),
        key=lambda scope: scope.start,
    )
    return ".".join((*(scope.name for scope in enclosing), name))


@dataclass(frozen=True, slots=True)
class Finding:
    line: str
    file: str
    kind: str
    item: str
    number: int | None = None
    message: str = ""


def finding_of(line: str, texts: Mapping[str, str]) -> Finding:
    file, _, rest = line.partition(":")
    number, _, message = rest.partition(":")
    before, _, quoted = message.partition("'")
    name, _, _ = quoted.partition("'")
    kind = next(reversed(before.split()), "")
    path = posix(file)
    text = texts.get(path)
    if not number.isdigit():
        return Finding(line, path, kind, name, message=message.strip())
    if text is None:
        return Finding(line, path, kind, name, int(number), message.strip())
    return Finding(
        line,
        path,
        kind,
        qualified(scopes(text), int(number), name),
        int(number),
        message.strip(),
    )


def run_by_pytest(finding: Finding) -> bool:
    *owners, name = finding.item.split(".")
    in_classes = all(owner.startswith("Test") for owner in owners)
    match finding.kind:
        case "class":
            named = in_classes and name.startswith("Test")
        case "function":
            named = not owners and (
                name.startswith("test_")
                or name in required(PYTEST_HOOKS, "function")
            )
        case "method":
            named = (
                bool(owners)
                and in_classes
                and (
                    name.startswith("test_")
                    or name in required(PYTEST_HOOKS, "method")
                )
            )
        case _:
            named = False
    return named and collected(finding.file)


def drops(entry: ExceptionEntry, finding: Finding) -> bool:
    return entry.covers(UNUSED, finding.file) and (
        not entry.names or finding.item in entry.names
    )


def bound(node: ast.AST) -> tuple[int, str] | None:
    match node:
        case ast.ClassDef() | ast.FunctionDef() | ast.AsyncFunctionDef():
            return node.lineno, node.name
        case ast.Name(ctx=ast.Store()):
            return node.lineno, node.id
        case ast.Attribute(ctx=ast.Store()):
            return node.lineno, node.attr
        case ast.alias():
            name, _, _ = (node.asname or node.name).partition(".")
            return node.lineno, name
        case ast.arg():
            return node.lineno, node.arg
        case _:
            return None


def items(text: str) -> FrozenList[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return FrozenList()
    found = scopes(text)
    return FrozenList(
        qualified(found, *binding)
        for node in ast.walk(tree)
        if (binding := bound(node))
    )


@dataclass(frozen=True, slots=True)
class Swept:
    side: Side
    paths: FrozenList[str]
    report: str
    other: FrozenList[str] | None = None


def stale(
    entry: ExceptionEntry,
    findings: Sequence[Finding],
    swept: Swept,
    texts: Mapping[str, str],
) -> FrozenList[str]:
    covered = FrozenList(
        path for file in swept.paths if matches(path := posix(file), entry.path)
    )
    here = FrozenList(path for path in covered if side_of(path) == swept.side)
    if not here:
        return FrozenList()
    defined_here = FrozenList(
        item for path in here for item in items(text(texts, path))
    )
    defined = FrozenList(
        item for path in covered for item in items(text(texts, path))
    )
    return FrozenList(
        (
            f"{EXCEPTIONS} ({entry.path}): unused name `{name}` matches no"
            " finding; fix: remove it from `names`"
        )
        for name in entry.names
        if (name in defined_here or name not in defined)
        and not any(
            finding.item == name and matches(finding.file, entry.path)
            for finding in findings
        )
    )


def vulture_findings(
    lines: Sequence[str], texts: Mapping[str, str]
) -> FrozenList[Finding]:
    return FrozenList(
        finding
        for line in lines
        if not run_by_pytest(finding := finding_of(line, texts))
    )


def filter_vulture(
    swept: Swept, texts: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    entries = exceptions.entries
    findings = vulture_findings(swept.report.splitlines(), texts)
    complete = findings + vulture_findings(swept.other or (), texts)
    kept = FrozenList(
        finding
        for finding in findings
        if not any(drops(entry, finding) for entry in entries)
    )
    paths = FrozenList(posix(path) for path in swept.paths)
    checked = FrozenList(path for path in paths if side_of(path) == swept.side)
    unchecked = FrozenList(
        path
        for path in paths
        if side_of(path) != swept.side and swept.other is None
    )
    broad = FrozenList(
        entry
        for entry in entries
        if entry.rule == UNUSED
        and not entry.names
        and any(matches(path, entry.path) for path in checked)
    )
    stale_broad = stale_issues(
        broad,
        FrozenList(
            ExceptionFinding(finding.file, UNUSED, finding.item)
            for finding in complete
        ),
        unchecked,
    )
    unmatched = FrozenList((
        *(f"{issue.path}: {issue.message}" for issue in stale_broad),
        *(
            line
            for entry in named(entries)
            for line in stale(entry, findings, swept, texts)
        ),
    ))
    return replace(
        listing(FrozenList(finding.line for finding in kept) + unmatched),
        findings=FrozenList((
            *(
                Reported(UNUSED, finding.message, finding.file, finding.number)
                for finding in kept
            ),
            *(Reported(UNUSED, line, EXCEPTIONS) for line in unmatched),
        )),
    )


def pairs_tests(
    side: Side, entries: Sequence[ExceptionEntry], paths: Sequence[str]
) -> bool:
    return side == "sources" and mixed_unused(entries, paths)


def swept_outcome(
    swept: Swept,
    texts: Mapping[str, str],
    exceptions: Exceptions,
    *,
    paired: bool,
) -> Outcome:
    outcome = filter_vulture(swept, texts, exceptions)
    failed = bool(outcome.lines) or (paired and swept.other is None)
    return replace(outcome, status=1 if failed else 0)


def vulture_paths(
    paths: Sequence[str], exceptions: Exceptions
) -> FrozenList[str]:
    entries = named(exceptions.entries)
    return FrozenList(
        file
        for file in paths
        if collected(path := posix(file))
        or any(matches(path, entry.path) for entry in entries)
    )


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
    path: str,
    excluded: Sequence[str],
    vitest_config: str,
    cwd: str,
    report: tuple[Literal["audit", "report"], str] | None = None,
) -> Outcome:
    json_config = path.endswith(".json")
    config = json.dumps(file_url(absolute(path, cwd)))
    import_attributes = ' with { type: "json" }' if json_config else ""
    vitest_path = json.dumps(vitest_config)
    vitest_options = f"{{ ...config.vitest, configFile: {vitest_path} }}"
    vitest = (
        f', ...(config?.testRunner === "vitest" ? {{ vitest: {vitest_options} }} : {{}})'
        if json_config and vitest_config
        else ""
    )
    kind, report_path = report or ("", "")
    audit = (
        stryker_audit(report_path)
        if kind == "audit"
        else stryker_report(report_path)
        if kind == "report"
        else ""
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
        setup.config, excluded, setup.vitest, setup.cwd, report
    )


def nextest_config(exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        line
        for glob in exceptions.paths(FLAKY)
        for line in (
            "[[profile.default.overrides]]",
            f"filter = {json.dumps(f'test(#{glob})')}",
            "retries = 1",
        )
    )
