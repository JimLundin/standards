import ast
import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import Issue
from checks.base.schema import (
    InvalidInputError,
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
    decoded,
)
from checks.base.values import required, text
from checks.rules.python.pyproject import PYPROJECT, load_pyproject
from checks.rules.repository.tool_config import (
    STRYKER_FIELDS,
    StrykerConfig,
    stryker_config_of,
)
from checks.rules.rust.clippy import CLIPPY, clippy_config
from checks.rules.rust.rust_config import (
    CARGO_CONFIG,
    CARGO_MANIFEST,
    MUTANTS_CONFIG,
    NEXTEST_CONFIG,
    cargo_lints,
    nextest_retries,
    proptest_cases,
)
from checks.rules.typescript.knip import config_of, config_wanted, refusals
from checks.rules.typescript.typescript_config import (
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
    from collections.abc import Iterator, Mapping, Sequence

    from checks.rules.python.pyproject import Basedpyright, ImportLinter, Ruff
    from checks.rules.rust.rust_config import CargoLints, Lint, LintLevel

WEAK = FrozenOrderedSet((
    "off",
    "none",
    "info",
    "information",
    "hint",
    "warn",
    "warning",
    "allow",
))
ALLOW_RANK = 0
DENY_RANK = 2
RANKS = FrozenOrderedDict({
    "allow": ALLOW_RANK,
    "warn": 1,
    "expect": 1,
    "deny": DENY_RANK,
    "forbid": 3,
})
PROPTEST_CASES = 16
VITEST_MODE_RUNS = re.compile(r"\b(\w+):\s*\{[^{}]*?\bruns:\s*(\d+)")
VITEST_CONFIGS_IN_ORDER_READ = FrozenList((
    "vitest.config.ts",
    "vite.config.ts",
))
PNPM_WORKSPACE = "pnpm-workspace.yaml"
PROJECT_FILES = FrozenOrderedDict({
    "python": FrozenList(("pyproject.toml",)),
    "rust": FrozenList((
        "Cargo.toml",
        "clippy.toml",
        ".clippy.toml",
        ".cargo/mutants.toml",
        ".cargo/config.toml",
        ".config/nextest.toml",
    )),
    "typescript": FrozenList((
        "oxlint.config.ts",
        "tsconfig.json",
        "stryker.config.json",
        "knip.json",
        "knip.jsonc",
        "vitest.config.ts",
        "vite.config.ts",
    )),
})
STANDARD_FILES = FrozenOrderedDict({
    "python": FrozenList(("python/pyproject.toml", "python/conftest.py")),
    "rust": FrozenList(("rust/Cargo.fragment.toml", "rust/clippy.toml")),
    "typescript": FrozenList((
        "typescript/oxlint.config.ts",
        "typescript/tsconfig.base.json",
        "typescript/stryker.config.json",
        "typescript/vitest.config.ts",
    )),
})


@dataclass(frozen=True, slots=True)
class Snapshot:
    files: FrozenList[str]
    project: FrozenOrderedDict[str, str]
    standards: FrozenOrderedDict[str, str]
    resolved: FrozenOrderedDict[str, str]
    records: Records = field(default_factory=FrozenOrderedDict)


def recorded[T](
    snapshot: Snapshot, schema: Schema[T], source: str | None
) -> T | Malformed | None:
    if source is not None:
        return decoded(snapshot.records, schema, source)
    return None


def drift(path: str, key: str, problem: str, fix: str) -> Issue:
    rule = f"drift:{key}"
    return Issue(
        path,
        (
            f"{problem}; fix: {fix}, or, if it can't apply, a `{rule}` exception"
            " with its reason"
        ),
        rule,
    )


def refusal(path: str, problem: str, fix: str) -> Issue:
    return Issue(path, f"{problem}; fix: {fix}")


def missing(
    path: str, key: str, standard: Sequence[str], project: Sequence[str]
) -> Iterator[Issue]:
    yield from (
        drift(
            path,
            f"{key}:{item}",
            f"{key} lacks `{item}`",
            f"add `{item}` to {key}",
        )
        for item in standard
        if item not in project
    )


def extra(
    path: str, key: str, project: Sequence[str], standard: Sequence[str]
) -> Iterator[Issue]:
    yield from (
        drift(
            path,
            f"{key}:{item}",
            f"{key} adds `{item}`",
            f"remove `{item}` from {key}",
        )
        for item in project
        if item not in standard
    )


def present(
    path: str, data: Mapping[str, object], keys: Sequence[str], prefix: str
) -> Iterator[Issue]:
    yield from hidden_settings(
        path, prefix, tuple((key, data.get(key)) for key in keys)
    )


def hidden_settings(
    path: str, prefix: str, settings: Sequence[tuple[str, object]]
) -> Iterator[Issue]:
    yield from (
        drift(
            path,
            f"{prefix}.{key}",
            f"{prefix}.{key} hides code from checks",
            f"remove {prefix}.{key}",
        )
        for key, value in settings
        if value
    )


def ruff_drift(standard: Ruff, project: Ruff) -> Iterator[Issue]:
    path, key = "pyproject.toml", "tool.ruff.lint"
    standard_lint = standard.get("lint", {})
    project_lint = project.get("lint", {})
    yield from missing(
        path,
        f"{key}.select",
        standard_lint.get("select", []),
        project_lint.get("select", []),
    )
    yield from extra(
        path,
        f"{key}.ignore",
        project_lint.get("ignore", []),
        standard_lint.get("ignore", []),
    )
    standard_files = standard_lint.get("per-file-ignores", {})
    for glob, rules in project_lint.get("per-file-ignores", {}).items():
        yield from extra(
            path,
            f"{key}.per-file-ignores.{glob}",
            rules,
            standard_files.get(glob, []),
        )
    banned = "flake8-tidy-imports"
    standard_tidy = standard_lint.get(banned, {})
    project_tidy = project_lint.get(banned, {})
    yield from missing(
        path,
        f"{key}.{banned}.banned-api",
        FrozenList(standard_tidy.get("banned-api", {})),
        FrozenList(project_tidy.get("banned-api", {})),
    )
    hidden = FrozenList(("extend-ignore", "extend-per-file-ignores", "exclude"))
    yield from present(path, project_lint, hidden, key)
    yield from present(
        path, project, FrozenList(("exclude", "extend-exclude")), "tool.ruff"
    )
    if standard.get("preview") is True and project.get("preview") is not True:
        yield drift(
            path,
            "tool.ruff.preview",
            "tool.ruff.preview is off",
            "set it to true",
        )


def basedpyright_drift(
    standard: Basedpyright, project: Basedpyright
) -> Iterator[Issue]:
    path, key = "pyproject.toml", "tool.basedpyright"
    mode = "typeCheckingMode"
    if project.get(mode) != standard.get(mode):
        wanted = standard.get(mode)
        yield drift(
            path,
            f"{key}.{mode}",
            f"{key}.{mode} is not `{wanted}`",
            f"set it to `{wanted}`",
        )
    yield from (
        drift(
            path,
            f"{key}.{name}",
            f"{key}.{name} weakens a check",
            f"remove {key}.{name}",
        )
        for name, value in project.items()
        if name not in standard
        and (value is False or (isinstance(value, str) and value in WEAK))
    )
    yield from present(path, project, FrozenList(("exclude", "ignore")), key)


def hypothesis_profiles(text: str | None) -> FrozenOrderedDict[str, int]:
    if text is None:
        return FrozenOrderedDict()
    return FrozenOrderedDict(
        (name.value, examples.value)
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "register_profile"
        and isinstance(name := next(iter(node.args), None), ast.Constant)
        and isinstance(name.value, str)
        for keyword in node.keywords
        if keyword.arg == "max_examples"
        and isinstance(examples := keyword.value, ast.Constant)
        and isinstance(examples.value, int)
    )


def intensity(
    path: str,
    key: str,
    setting: str,
    standard: Mapping[str, int],
    project: Mapping[str, int],
) -> Iterator[Issue]:
    for name, value in standard.items():
        actual = project.get(name)
        if actual is None or actual < value:
            yield drift(
                path,
                f"{key}.{name}",
                f"{key} `{name}` runs fewer than {value} cases",
                f"set its {setting} to at least {value}",
            )


def layered(data: ImportLinter) -> bool:
    return any(
        contract.type == "layers" and contract.exhaustive
        for contract in data.contracts
    )


def parsed(text: str) -> ast.Module:
    try:
        return ast.parse(text)
    except SyntaxError:
        return ast.Module()


def binds_all(text: str) -> bool:
    return any(
        isinstance(node, ast.Name)
        and node.id == "__all__"
        and isinstance(node.ctx, ast.Store)
        for node in ast.walk(parsed(text))
    )


def hiding_aliases(file: str, text: str) -> Iterator[ast.alias]:
    module = parsed(text)
    read = FrozenOrderedSet(
        node.id
        for node in ast.walk(module)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    )
    _, _, filename = file.rpartition("/")
    package = filename == "__init__.py"
    return (
        alias
        for node in ast.walk(module)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
        if alias.asname == alias.name
        or (package and alias.asname and alias.asname not in read)
    )


PYTHON_STANDARD = "python/pyproject.toml"


def python_drift(snapshot: Snapshot) -> Iterator[Issue]:
    path = "pyproject.toml"
    standard_path = PYTHON_STANDARD
    standard = load_pyproject(
        recorded(snapshot, PYPROJECT, snapshot.standards.get(standard_path)),
        path=standard_path,
    ).tool
    project = load_pyproject(
        recorded(snapshot, PYPROJECT, snapshot.project.get(path))
    ).tool
    if project.ruff:
        yield from ruff_drift(standard.ruff, project.ruff)
    if project.basedpyright:
        yield from basedpyright_drift(
            standard.basedpyright or {}, project.basedpyright
        )
    if project.vulture is not None:
        yield refusal(
            path,
            "tool.vulture would take code out of unused, and vulture never reads it",
            "remove tool.vulture, or name the items it kept in an `unused` exception",
        )
    yield from (
        refusal(
            file,
            "__all__ would keep its names out of unused",
            "remove __all__, or name a library's public items in an `unused` exception",
        )
        for file, text in snapshot.project.items()
        if file.endswith((".py", ".pyw")) and binds_all(text)
    )
    yield from (
        refusal(
            file,
            f"`{alias.name} as {alias.asname}` would keep {alias.name} out of unused",
            "import it without `as`, or name a library's public items in an `unused` exception",
        )
        for file, text in snapshot.project.items()
        if file.endswith((".py", ".pyw"))
        for alias in hiding_aliases(file, text)
    )
    yield from missing(
        path,
        "tool.pytest.addopts",
        standard.pytest.addopts,
        project.pytest.addopts,
    )
    mutmut = project.mutmut
    yield from hidden_settings(
        path,
        "tool.mutmut",
        (
            ("do_not_mutate", mutmut.do_not_mutate),
            ("only_mutate", mutmut.only_mutate),
            ("do_not_mutate_patterns", mutmut.do_not_mutate_patterns),
        ),
    )
    yield from missing(
        path,
        "tool.mutmut.pytest_add_cli_args",
        standard.mutmut.pytest_add_cli_args,
        mutmut.pytest_add_cli_args,
    )
    if layered(standard.importlinter) and not layered(project.importlinter):
        yield drift(
            path,
            "tool.importlinter.layers",
            "tool.importlinter lacks an exhaustive layers contract",
            "add a `layers` contract with `exhaustive = true`",
        )
    conftests = FrozenList(
        file for file in snapshot.files if file.endswith("conftest.py")
    )
    profiles = FrozenOrderedDict(
        (name, value)
        for file in conftests
        for name, value in hypothesis_profiles(
            snapshot.project.get(file)
        ).items()
    )
    yield from intensity(
        next(iter(conftests), "tests/conftest.py"),
        "hypothesis",
        "max_examples",
        hypothesis_profiles(snapshot.standards.get("python/conftest.py")),
        profiles,
    )


def level(value: Lint) -> LintLevel:
    return value if isinstance(value, str) else value.get("level")


def priority(value: Lint) -> int:
    return value.get("priority", 0) if isinstance(value, dict) else 0


def overridden(lints: Mapping[str, Lint], value: Lint) -> bool:
    return any(
        RANKS.get(level(other), ALLOW_RANK) > ALLOW_RANK
        and priority(other) > priority(value)
        for other in lints.values()
    )


def rust_lint_problem(
    key: str, value: Lint, setting: Lint | None, actual: Mapping[str, Lint]
) -> Iterator[Issue]:
    needed = RANKS.get(level(value), ALLOW_RANK)
    current = RANKS.get(level(setting)) if setting is not None else None
    if needed == ALLOW_RANK and (
        setting is None or current != needed or overridden(actual, setting)
    ):
        yield drift(
            "Cargo.toml",
            key,
            f"{key} is stricter than the standard's `allow`",
            "set it to `allow`, at a priority no lower than any stricter entry",
        )
    elif current is None or current < needed:
        yield drift(
            "Cargo.toml",
            key,
            f"{key} is weaker than `{level(value)}`",
            f"set it to `{level(value)}`",
        )


def rust_lint_drift(
    standard: CargoLints, project: CargoLints
) -> Iterator[Issue]:
    for group, wanted, actual in (
        ("rust", standard.get("rust", {}), project.get("rust", {})),
        ("clippy", standard.get("clippy", {}), project.get("clippy", {})),
    ):
        key = f"lints.{group}"
        for name, value in wanted.items():
            yield from rust_lint_problem(
                f"{key}.{name}", value, actual.get(name), actual
            )
        yield from (
            drift(
                "Cargo.toml",
                f"{key}.{name}",
                f"{key}.{name} relaxes a lint",
                "remove it",
            )
            for name, value in actual.items()
            if name not in wanted
            and RANKS.get(level(value), ALLOW_RANK) < DENY_RANK
        )


def clippy_drift(
    standard_source: str | None, project_source: str, records: Records
) -> Iterator[Issue]:
    standard = clippy_config(accepted(records, CLIPPY, standard_source or ""))
    project = clippy_config(accepted(records, CLIPPY, project_source))
    for key, wanted, actual in (
        (
            "disallowed-types",
            standard.disallowed_types,
            project.disallowed_types,
        ),
        (
            "disallowed-methods",
            standard.disallowed_methods,
            project.disallowed_methods,
        ),
        (
            "disallowed-macros",
            standard.disallowed_macros,
            project.disallowed_macros,
        ),
    ):
        yield from missing(
            "clippy.toml",
            key,
            FrozenList(entry.path for entry in wanted),
            FrozenList(entry.path for entry in actual),
        )


CARGO_FRAGMENT = "rust/Cargo.fragment.toml"
CLIPPY_STANDARD = "rust/clippy.toml"
MUTANTS = ".cargo/mutants.toml"
NEXTEST = ".config/nextest.toml"
CARGO_SETTINGS = ".cargo/config.toml"


def project_clippy(snapshot: Snapshot) -> str | None:
    return snapshot.project.get(
        "clippy.toml", snapshot.project.get(".clippy.toml")
    )


def rust_wanted(snapshot: Snapshot) -> FrozenList[Wanted]:
    clippy = project_clippy(snapshot)
    return FrozenList((
        Wanted(CARGO_MANIFEST, snapshot.standards.get(CARGO_FRAGMENT) or ""),
        Wanted(CARGO_MANIFEST, snapshot.project.get("Cargo.toml") or ""),
        Wanted(CLIPPY, snapshot.standards.get(CLIPPY_STANDARD) or ""),
        *((Wanted(CLIPPY, clippy),) if clippy is not None else ()),
        Wanted(MUTANTS_CONFIG, text(snapshot.project, MUTANTS)),
        Wanted(NEXTEST_CONFIG, snapshot.project.get(NEXTEST) or ""),
        Wanted(CARGO_CONFIG, snapshot.project.get(CARGO_SETTINGS) or ""),
    ))


def rust_drift(snapshot: Snapshot) -> Iterator[Issue]:
    fragment = cargo_lints(
        accepted(
            snapshot.records,
            CARGO_MANIFEST,
            snapshot.standards.get(CARGO_FRAGMENT) or "",
        )
    )
    lints = cargo_lints(
        accepted(
            snapshot.records,
            CARGO_MANIFEST,
            snapshot.project.get("Cargo.toml") or "",
        )
    )
    if lints:
        yield from rust_lint_drift(fragment, lints)
    clippy = project_clippy(snapshot)
    if clippy is not None:
        yield from clippy_drift(
            snapshot.standards.get(CLIPPY_STANDARD), clippy, snapshot.records
        )
    yield from present(
        MUTANTS,
        accepted(
            snapshot.records, MUTANTS_CONFIG, text(snapshot.project, MUTANTS)
        ),
        FrozenList((
            "exclude_globs",
            "exclude_re",
            "examine_globs",
            "examine_re",
        )),
        "mutants",
    )
    if nextest_retries(
        accepted(
            snapshot.records,
            NEXTEST_CONFIG,
            snapshot.project.get(NEXTEST) or "",
        )
    ):
        yield Issue(
            NEXTEST,
            (
                "retries hide failing tests; fix: remove them and make each test"
                " deterministic, or, if one can't be, a `flaky` exception naming"
                " it with its reason"
            ),
            "drift:nextest.retries",
        )
    cases = proptest_cases(
        accepted(
            snapshot.records,
            CARGO_CONFIG,
            snapshot.project.get(CARGO_SETTINGS) or "",
        )
    )
    if cases is not None and cases < PROPTEST_CASES:
        yield drift(
            CARGO_SETTINGS,
            "env.PROPTEST_CASES",
            f"PROPTEST_CASES is below {PROPTEST_CASES}",
            f"set it to at least {PROPTEST_CASES}",
        )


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


def weaker(
    path: str,
    key: str,
    standard: Mapping[str, RuleSetting],
    project: Mapping[str, RuleSetting],
) -> Iterator[Issue]:
    for name, value in standard.items():
        wanted, actual = (
            rule_severity(value) or "off",
            rule_severity(project.get(name)) or "off",
        )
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
    match option:
        case str():
            yield option
        case dict():
            if isinstance(name := option.get("name"), str):
                yield name
            if isinstance(paths := option.get("paths"), list):
                yield from (
                    name for path in paths for name in option_names(path)
                )

        case _:
            return


def restricted(value: RuleSetting | None) -> FrozenList[str]:
    options = value[1:] if isinstance(value, list) else []
    return FrozenList(
        name for option in options for name in option_names(option)
    )


def oxlint_overrides(
    config: OxlintConfig,
) -> FrozenOrderedSet[tuple[str, str, Severity]]:
    return FrozenOrderedSet(
        (",".join(override.files), rule, rule_severity(value) or "off")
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
        < required(OXLINT_RANKS, rule_severity(wanted.get(rule)) or "off")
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
    standard_path = f"typescript/{path}"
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
TSCONFIG_BASE = "typescript/tsconfig.base.json"
STRYKER = "stryker.config.json"
STRYKER_STANDARD = f"typescript/{STRYKER}"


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
        (OXLINT_SETTINGS, snapshot.resolved.get(f"typescript/{OXLINT}")),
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


def python_wanted(snapshot: Snapshot) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(PYPROJECT, source)
        for source in (
            snapshot.standards.get(PYTHON_STANDARD),
            snapshot.project.get("pyproject.toml"),
        )
        if source is not None
    )


def typescript_drift(snapshot: Snapshot) -> Iterator[Issue]:
    folder = "typescript/"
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
        for found in refusals(knip.fields, snapshot.files)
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


DRIFT = FrozenOrderedDict({
    "python": python_drift,
    "rust": rust_drift,
    "typescript": typescript_drift,
})
WANTED = FrozenOrderedDict({
    "python": python_wanted,
    "rust": rust_wanted,
    "typescript": typescript_wanted,
})
