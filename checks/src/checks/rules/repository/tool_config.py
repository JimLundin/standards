import ast
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, TypedDict
from urllib.parse import quote

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import DecodeError, JsonValue, decode_json
from checks.base.exceptions import (
    EXCEPTIONS,
    FLAKY,
    MUTATION,
    UNUSED,
    ExceptionEntry,
    Exceptions,
    exceptions_in,
    kind,
    named,
    oxlint_rule,
)
from checks.base.package_json import load_package_json
from checks.base.sides import SIDES, collected, side_of, tests_of
from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import (
    Inputs,
    Outcome,
    Request,
    absolute,
    listing,
    matches,
    normalized,
    operands,
    option,
    posix,
    required,
    text,
)
from checks.rules.python.pyproject import load_pyproject
from checks.rules.python.python_source import (
    concluded,
    stale_finding,
    stale_found,
    stale_line,
)
from checks.rules.typescript import typescript_entry, typescript_layers
from checks.rules.typescript.typescript_measure import entries, records

if TYPE_CHECKING:
    from collections.abc import Callable


TEST_IGNORES = FrozenList((
    "assert",
    "implicit-namespace-package",
    "magic-value-comparison",
))


def ruff_config(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    rules: FrozenOrderedDict[str, FrozenList[str]] = FrozenOrderedDict(
        (glob, TEST_IGNORES) for glob in tests_of("python")
    )
    entries = (
        ()
        if "--without-exceptions" in arguments
        else exceptions_in(inputs).entries
    )
    for entry in entries:
        if kind("python", entry.rule) == "ruff":
            known = rules.get(entry.path, FrozenList())
            rules |= {entry.path: FrozenList((*known, entry.rule))}
    pairs = ", ".join(
        f"{json.dumps(path)} = {json.dumps(list(names))}"
        for path, names in rules.items()
    )
    return listing((f"lint.extend-per-file-ignores = {{{pairs}}}",))


class RuffFinding(TypedDict):
    code: str | None
    name: str | None
    filename: str


def ruff_stale_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    files, *_ = arguments
    return Request(FrozenList((EXCEPTIONS, files)), stdin=True)


def ruff_path(path: str, cwd: str) -> str:
    return normalized(absolute(path, cwd)).removeprefix(f"{normalized(cwd)}/")


def ruff_stale(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    listing_path, *tracked = arguments
    scanned = FrozenOrderedSet(
        ruff_path(path, inputs.cwd)
        for path in required(inputs.texts, listing_path).splitlines()
    )
    found = decode_json(inputs.stdin, list[RuffFinding])
    invalid = FrozenOrderedSet(
        ruff_path(item.get("filename"), inputs.cwd)
        for item in found
        if item.get("code") in {None, "invalid-syntax"}
    )
    checked = FrozenList(path for path in scanned if path not in invalid)
    unchecked = FrozenList(
        path for path in (*tracked, *invalid) if path not in checked
    )
    exceptions = exceptions_in(inputs)
    selectors = FrozenOrderedSet(
        entry.rule
        for entry in exceptions.entries
        if kind("python", entry.rule) == "ruff"
    )
    evidence = FrozenList(
        ExceptionFinding(ruff_path(item.get("filename"), inputs.cwd), rule)
        for item in found
        if (code := item.get("code")) and code != "invalid-syntax"
        for rule in selectors
        if rule == "ALL" or rule == item.get("name") or code.startswith(rule)
    )
    stale = stale_found("ruff", checked, exceptions, evidence, unchecked)
    return concluded("ruff", (), stale) if stale else Outcome()


def named_config(arguments: Sequence[str], _inputs: Inputs) -> Request:
    path, *_ = arguments
    return Request(FrozenList((path,)))


def basedpyright_config(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    path, *extra_paths = arguments
    project = load_pyproject(required(inputs.texts, path), path=path)
    config = project.tool.basedpyright
    if config is None:
        message = f"{path}: missing tool.basedpyright"
        raise KeyError(message)
    return listing((json.dumps({**config, "extraPaths": extra_paths}),))


def installed_version(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    (path,) = arguments
    manifest = load_package_json(required(inputs.texts, path))
    match manifest:
        case {"version": version}:
            return listing((version,))
        case _:
            message = f"{path}: missing version"
            return Outcome(FrozenList((message,)), status=1)


def globs(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    (rule,) = arguments
    paths = exceptions_in(inputs).paths(rule)
    return Outcome(FrozenList((json.dumps(paths),)))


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


def oxlint_config(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    path, *files = operands(arguments)
    config = json.dumps(file_url(absolute(path, inputs.cwd)))
    shared_path = absolute(option(arguments, "--standard=") or path, inputs.cwd)
    imports = (
        f"import config from {config};\n"
        f"import standard from {json.dumps(file_url(shared_path))};\n"
    )
    if inspection := option(arguments, "--inspection="):
        return oxlint_inspection(inspection, shared_path, imports)
    options = (
        "\toptions: { ...standard.options, ...config.options,"
        + (" typeAware: false," if "--untyped" in arguments else "")
        + ' reportUnusedDisableDirectives: "error" },\n'
    )
    audit = "--audit" in arguments
    exceptions = (
        Exceptions(FrozenList(), FrozenList())
        if audit
        else exceptions_in(inputs)
    )
    placed = typescript_layers.placed(files, inputs.texts)
    if issues := typescript_layers.layer_issues(placed.unknown):
        return Outcome(issues, 1)
    mounts = typescript_entry.mounts(
        entries(records(text(inputs.texts, option(arguments, "--mounts="))))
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
        placed.placements, exceptions, inputs.texts
    ) + typescript_layers.ui_overrides(placed.placements, mounts)
    if layer:
        configs |= {
            (OXLINT_AUDIT_IMPORTS if audit else OXLINT_IMPORTS): (
                oxlint_layer_config(imports, layer, exceptions)
            )
        }
    return Outcome(FrozenList(configs), writes=configs)


def module_files(module: str) -> FrozenList[str]:
    base = module.replace(".", "/")
    return FrozenList(
        f"{root}{base}{suffix}"
        for root in ("src/", "")
        for suffix in (".py", "/__init__.py")
    )


@dataclass(frozen=True, slots=True)
class MutmutMetadata:
    exit_code_by_key: Mapping[str, int | None]


def mutant_metadata(path: str) -> str:
    return f"mutants/{path}.meta"


def filter_mutmut_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    report = option(arguments, "--run-log=")
    return Request(
        FrozenList((
            EXCEPTIONS,
            *filter(None, (report,)),
            *map(mutant_metadata, operands(arguments)),
        )),
        stdin=True,
    )


@dataclass(frozen=True, slots=True)
class MutmutResult:
    line: str
    file: str | None
    paths: FrozenList[str]
    incomplete: bool


def mutant_result(line: str, paths: Mapping[str, str]) -> MutmutResult:
    key, _, status = line.strip().partition(": ")
    file = paths.get(key)
    module, _, _ = key.rpartition(".")
    owned = FrozenList((file,)) if file else module_files(module)
    incomplete = status in {
        "not checked",
        "check was interrupted by user",
        "skipped",
    }
    return MutmutResult(line, file, owned, incomplete)


def filter_mutmut(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    exceptions = exceptions_in(inputs)
    paths = operands(arguments)
    metadata = FrozenOrderedDict(
        (path, decode_json(data, MutmutMetadata).exit_code_by_key)
        for path in paths
        if (data := inputs.texts.get(mutant_metadata(path))) is not None
    )
    by_key = FrozenOrderedDict(
        (key, path) for path, keys in metadata.items() for key in keys
    )
    found = FrozenList(
        mutant_result(line, by_key) for line in inputs.stdin.splitlines()
    )
    kept = FrozenList(
        result
        for result in found
        if not any(exceptions.covers(MUTATION, file) for file in result.paths)
    )
    run_log = text(inputs.texts, option(arguments, "--run-log="))
    unchecked = FrozenList((
        *(
            path
            for path in paths
            if path not in metadata
            or f"Unsupported syntax in {path} (" in run_log
        ),
        *(
            path
            for result in found
            if result.incomplete
            for path in result.paths
        ),
    ))
    evidence = FrozenList(
        ExceptionFinding(path, MUTATION)
        for result in found
        if not result.incomplete
        for path in result.paths
    )
    stale = stale_found(
        MUTATION, FrozenList(metadata), exceptions, evidence, unchecked
    )
    outcome = listing((
        *(result.line for result in kept),
        *(stale_line(issue) for issue in stale),
    ))
    return replace(
        outcome,
        findings=FrozenList((
            *(
                Reported(MUTATION, result.line.strip(), result.file)
                for result in kept
                if result.line.strip()
            ),
            *(stale_finding(MUTATION, issue) for issue in stale),
        )),
    )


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


def stale(
    entry: ExceptionEntry,
    findings: Sequence[Finding],
    arguments: Sequence[str],
    texts: Mapping[str, str],
) -> FrozenList[str]:
    side = SIDES.get(option(arguments, "--side="))
    covered = FrozenList(
        path
        for file in operands(arguments)
        if matches(path := posix(file), entry.path)
    )
    here = FrozenList(path for path in covered if side_of(path) == side)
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
    lines: Sequence[str], inputs: Inputs
) -> FrozenList[Finding]:
    return FrozenList(
        finding
        for line in lines
        if not run_by_pytest(finding := finding_of(line, inputs.texts))
    )


def filter_vulture(
    arguments: Sequence[str], inputs: Inputs, other: Sequence[str] | None = None
) -> Outcome:
    entries = exceptions_in(inputs).entries
    findings = vulture_findings(inputs.stdin.splitlines(), inputs)
    complete = findings + vulture_findings(other or (), inputs)
    kept = FrozenList(
        finding
        for finding in findings
        if not any(drops(entry, finding) for entry in entries)
    )
    side = SIDES.get(option(arguments, "--side="))
    paths = FrozenList(posix(path) for path in operands(arguments))
    checked = FrozenList(path for path in paths if side_of(path) == side)
    unchecked = FrozenList(
        path for path in paths if side_of(path) != side and other is None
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
            for line in stale(entry, findings, arguments, inputs.texts)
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


def filter_vulture_request(arguments: Sequence[str], inputs: Inputs) -> Request:
    entries = named(exceptions_in(inputs).entries)
    covered = FrozenList(
        file
        for file in operands(arguments)
        if collected(path := posix(file))
        or any(matches(path, entry.path) for entry in entries)
    )
    return Request(FrozenList((EXCEPTIONS, *covered)), stdin=True)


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


def stryker_config_of(
    text: str | None, *, path: str = "stryker.config.json"
) -> StrykerConfig:
    try:
        fields = (
            decode_json(text, StrykerFields)
            if text is not None
            else StrykerFields()
        )
    except DecodeError as error:
        detail = f"{path}: {error}"
        raise DecodeError(detail) from None
    thresholds = fields.get("thresholds", {})
    return StrykerConfig(
        fields,
        FrozenList(fields.get("mutate", ())),
        fields.get("vitest", {}),
        thresholds.get("break"),
    )


def mutation_exclusions(
    inputs: Inputs, layer_map: str | None, *, audit: bool = False
) -> FrozenList[str]:
    outer_files = (
        typescript_layers.outer_files(text(inputs.texts, layer_map), layer_map)
        if layer_map is not None
        else ()
    )
    exceptions = () if audit else exceptions_in(inputs).paths(MUTATION)
    return FrozenList(f"!{glob}" for glob in (*exceptions, *outer_files))


def stryker_mutate(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    path, *maps = arguments
    excepted = mutation_exclusions(inputs, next(iter(maps), None))
    if not excepted:
        return Outcome()
    config = stryker_config_of(inputs.texts.get(path), path=path)
    return listing((",".join((*config.mutate, *excepted)),))


STRYKER_CONFIG = "node_modules/.cache/standards/stryker.config.json"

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


def stryker_config(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    path, vitest_config, *maps = operands(arguments)
    layer_map = next(iter(maps), None)
    if audit_report := option(arguments, "--audit="):
        return stryker_wrapper(
            path,
            mutation_exclusions(inputs, layer_map, audit=True),
            vitest_config,
            inputs.cwd,
            ("audit", audit_report),
        )
    if report := option(arguments, "--report="):
        return stryker_wrapper(
            path,
            mutation_exclusions(inputs, layer_map),
            vitest_config,
            inputs.cwd,
            ("report", report),
        )
    if layer_map is not None and (
        excluded := mutation_exclusions(inputs, layer_map)
    ):
        return stryker_wrapper(path, excluded, vitest_config, inputs.cwd)
    if not vitest_config or not path.endswith(".json"):
        return Outcome()
    config = stryker_config_of(inputs.texts.get(path), path=path)
    if config.fields.get("testRunner") != "vitest":
        return Outcome()
    copy = {
        **config.fields,
        "vitest": {**config.vitest, "configFile": vitest_config},
    }
    return Outcome(
        FrozenList((STRYKER_CONFIG,)),
        writes=FrozenOrderedDict({STRYKER_CONFIG: json.dumps(copy)}),
    )


def nextest_config(_: Sequence[str], inputs: Inputs) -> Outcome:
    return listing(
        FrozenList(
            line
            for glob in exceptions_in(inputs).paths(FLAKY)
            for line in (
                "[[profile.default.overrides]]",
                f"filter = {json.dumps(f'test(#{glob})')}",
                "retries = 1",
            )
        )
    )


def exceptions_only(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS,)))


def oxlint_request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    files = operands(arguments)
    _, *sources = files or ("",)
    measured = option(arguments, "--mounts=")
    return Request(
        FrozenList((
            EXCEPTIONS,
            *((measured,) if measured else ()),
            *typescript_layers.manifests(sources),
            *sources,
        ))
    )


def with_named(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS, *operands(arguments))))


def with_stdin(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS,)), stdin=True)


type Step[T] = Callable[[Sequence[str], Inputs], T]

COMMANDS: FrozenOrderedDict[str, tuple[Step[Request], Step[Outcome]]] = (
    FrozenOrderedDict({
        "ruff-config": (exceptions_only, ruff_config),
        "ruff-stale": (ruff_stale_request, ruff_stale),
        "basedpyright-config": (named_config, basedpyright_config),
        "installed-version": (named_config, installed_version),
        "globs": (exceptions_only, globs),
        "oxlint-config": (oxlint_request, oxlint_config),
        "filter-mutmut": (filter_mutmut_request, filter_mutmut),
        "filter-vulture": (filter_vulture_request, filter_vulture),
        "stryker-mutate": (with_named, stryker_mutate),
        "stryker-config": (with_named, stryker_config),
        "nextest-config": (exceptions_only, nextest_config),
    })
)
