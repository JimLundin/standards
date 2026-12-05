import json
from dataclasses import replace
from functools import partial
from itertools import starmap
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.exceptions import Issue
from checks.base.schema import InvalidInputError, Records, Wanted
from checks.rules.python.drift import (
    hypothesis_profiles,
    python_drift,
    python_wanted,
)
from checks.rules.repository.drift import Snapshot
from checks.rules.rust.drift import rust_drift, rust_wanted
from checks.rules.typescript.drift import (
    printed,
    typescript_drift,
    typescript_wanted,
    vitest_runs,
)
from tests.helpers import assert_each_names_the_fix
from tests.texts import proptest_cases, staged


def wanted_of(bare: Snapshot, records: Records) -> FrozenList[Wanted]:
    held = replace(bare, records=records)
    return FrozenList(
        each
        for want in (python_wanted, rust_wanted, typescript_wanted)
        for each in want(held)
    )


def snapshot(
    project: Mapping[str, str],
    standards: Mapping[str, str],
    files: Sequence[str] = (),
    resolved: Mapping[str, str] | None = None,
) -> Snapshot:
    bare = Snapshot(
        FrozenList(files or tuple(project)),
        FrozenOrderedDict(project),
        FrozenOrderedDict(standards),
        FrozenOrderedDict(resolved or {}),
    )
    return replace(bare, records=staged(partial(wanted_of, bare)))


def issues(*entries: tuple[str, str, str]) -> FrozenList[Issue]:
    found = FrozenList(
        Issue(
            path,
            (
                f"{problem}, or, if it can't apply, a `drift:{key}` exception"
                " with its reason"
            ),
            f"drift:{key}",
        )
        for path, key, problem in entries
    )
    assert_each_names_the_fix(found)
    return found


def refused(*entries: tuple[str, str]) -> FrozenList[Issue]:
    found = FrozenList(starmap(Issue, entries))
    assert_each_names_the_fix(found)
    return found


STANDARD_PYPROJECT = """
[tool.ruff]
preview = true
[tool.ruff.lint]
select = ["ALL"]
ignore = ["D"]
[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"os.environ".msg = "x"
"sys.argv".msg = "y"
[tool.basedpyright]
typeCheckingMode = "all"
reportAny = "error"
[tool.pytest]
addopts = ["--a", "--b"]
[tool.mutmut]
pytest_add_cli_args = ["--m"]
[[tool.importlinter.contracts]]
type = "layers"
exhaustive = true
"""
STANDARD_CONFTEST = """
from hypothesis import settings
settings.register_profile("fast", max_examples=10)
settings.register_profile("full", max_examples=1000)
"""
PYTHON_STANDARDS = FrozenOrderedDict({
    "python/pyproject.toml": STANDARD_PYPROJECT,
    "python/conftest.py": STANDARD_CONFTEST,
})


def test_python_project_matching_the_standard_has_no_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == ()


def test_python_project_without_sections_reports_what_it_needs() -> None:
    found = tuple(
        python_drift(snapshot({"pyproject.toml": ""}, PYTHON_STANDARDS))
    )
    assert found == issues(
        (
            "pyproject.toml",
            "tool.pytest.addopts:--a",
            "tool.pytest.addopts lacks `--a`; fix: add `--a` to tool.pytest.addopts",
        ),
        (
            "pyproject.toml",
            "tool.pytest.addopts:--b",
            "tool.pytest.addopts lacks `--b`; fix: add `--b` to tool.pytest.addopts",
        ),
        (
            "pyproject.toml",
            "tool.mutmut.pytest_add_cli_args:--m",
            "tool.mutmut.pytest_add_cli_args lacks `--m`; fix: add `--m` to tool.mutmut.pytest_add_cli_args",
        ),
        (
            "pyproject.toml",
            "tool.importlinter.layers",
            "tool.importlinter lacks an exhaustive layers contract; fix: add a `layers` contract with `exhaustive = true`",
        ),
        (
            "tests/conftest.py",
            "hypothesis.fast",
            "hypothesis `fast` runs fewer than 10 cases; fix: set its max_examples to at least 10",
        ),
        (
            "tests/conftest.py",
            "hypothesis.full",
            "hypothesis `full` runs fewer than 1000 cases; fix: set its max_examples to at least 1000",
        ),
    )


WEAK_PYPROJECT = """
[tool.ruff]
exclude = ["a"]
extend-exclude = ["b"]
[tool.ruff.lint]
select = ["E"]
ignore = ["D", "E501"]
extend-ignore = ["F"]
extend-per-file-ignores = {"x" = ["F"]}
exclude = ["c"]
[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "PLR2004"]
"src/**" = ["T201"]
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"sys.argv".msg = "y"
[tool.basedpyright]
typeCheckingMode = "standard"
reportAny = false
reportUnknown = "warning"
strictListInference = true
exclude = ["d"]
ignore = ["e"]
[tool.pytest]
addopts = ["--b"]
[tool.mutmut]
do_not_mutate = ["x"]
only_mutate = ["y"]
do_not_mutate_patterns = ["z"]
pytest_add_cli_args = ["--m"]
[[tool.importlinter.contracts]]
type = "layers"
exhaustive = false
[[tool.importlinter.contracts]]
type = "forbidden"
exhaustive = true
"""
WEAK_CONFTEST = """
from hypothesis import settings
settings.register_profile("fast", max_examples=9)
settings.register_profile("full", max_examples=5000)
"""


def test_python_project_that_weakens_every_check() -> None:
    project = {
        "pyproject.toml": WEAK_PYPROJECT,
        "pkg/tests/conftest.py": WEAK_CONFTEST,
    }
    found = tuple(python_drift(snapshot(project, PYTHON_STANDARDS)))
    lint = "tool.ruff.lint"
    pyright = "tool.basedpyright"
    path = "pyproject.toml"
    assert found == issues(
        (
            path,
            f"{lint}.select:ALL",
            f"{lint}.select lacks `ALL`; fix: add `ALL` to {lint}.select",
        ),
        (
            path,
            f"{lint}.ignore:E501",
            f"{lint}.ignore adds `E501`; fix: remove `E501` from {lint}.ignore",
        ),
        (
            path,
            f"{lint}.per-file-ignores.tests/**:PLR2004",
            f"{lint}.per-file-ignores.tests/** adds `PLR2004`; fix: remove `PLR2004` from {lint}.per-file-ignores.tests/**",
        ),
        (
            path,
            f"{lint}.per-file-ignores.src/**:T201",
            f"{lint}.per-file-ignores.src/** adds `T201`; fix: remove `T201` from {lint}.per-file-ignores.src/**",
        ),
        (
            path,
            f"{lint}.flake8-tidy-imports.banned-api:os.environ",
            f"{lint}.flake8-tidy-imports.banned-api lacks `os.environ`; fix: add `os.environ` to {lint}.flake8-tidy-imports.banned-api",
        ),
        (
            path,
            f"{lint}.extend-ignore",
            f"{lint}.extend-ignore hides code from checks; fix: remove {lint}.extend-ignore",
        ),
        (
            path,
            f"{lint}.extend-per-file-ignores",
            f"{lint}.extend-per-file-ignores hides code from checks; fix: remove {lint}.extend-per-file-ignores",
        ),
        (
            path,
            f"{lint}.exclude",
            f"{lint}.exclude hides code from checks; fix: remove {lint}.exclude",
        ),
        (
            path,
            "tool.ruff.exclude",
            "tool.ruff.exclude hides code from checks; fix: remove tool.ruff.exclude",
        ),
        (
            path,
            "tool.ruff.extend-exclude",
            "tool.ruff.extend-exclude hides code from checks; fix: remove tool.ruff.extend-exclude",
        ),
        (
            path,
            "tool.ruff.preview",
            "tool.ruff.preview is off; fix: set it to true",
        ),
        (
            path,
            f"{pyright}.typeCheckingMode",
            f"{pyright}.typeCheckingMode is not `all`; fix: set it to `all`",
        ),
        (
            path,
            f"{pyright}.reportUnknown",
            f"{pyright}.reportUnknown weakens a check; fix: remove {pyright}.reportUnknown",
        ),
        (
            path,
            f"{pyright}.exclude",
            f"{pyright}.exclude hides code from checks; fix: remove {pyright}.exclude",
        ),
        (
            path,
            f"{pyright}.ignore",
            f"{pyright}.ignore hides code from checks; fix: remove {pyright}.ignore",
        ),
        (
            path,
            "tool.pytest.addopts:--a",
            "tool.pytest.addopts lacks `--a`; fix: add `--a` to tool.pytest.addopts",
        ),
        (
            path,
            "tool.mutmut.do_not_mutate",
            "tool.mutmut.do_not_mutate hides code from checks; fix: remove tool.mutmut.do_not_mutate",
        ),
        (
            path,
            "tool.mutmut.only_mutate",
            "tool.mutmut.only_mutate hides code from checks; fix: remove tool.mutmut.only_mutate",
        ),
        (
            path,
            "tool.mutmut.do_not_mutate_patterns",
            "tool.mutmut.do_not_mutate_patterns hides code from checks; fix: remove tool.mutmut.do_not_mutate_patterns",
        ),
        (
            path,
            "tool.importlinter.layers",
            "tool.importlinter lacks an exhaustive layers contract; fix: add a `layers` contract with `exhaustive = true`",
        ),
        (
            "pkg/tests/conftest.py",
            "hypothesis.fast",
            "hypothesis `fast` runs fewer than 10 cases; fix: set its max_examples to at least 10",
        ),
    )


def test_a_python_project_s_vulture_config_is_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT
        + '[tool.vulture]\nignore_names = ["_never_called"]\n',
        "tests/conftest.py": STANDARD_CONFTEST,
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == refused((
        "pyproject.toml",
        "tool.vulture would take code out of unused, and vulture never reads it; fix: remove tool.vulture, or name the items it kept in an `unused` exception",
    ))


def test_a_python_file_s_all_is_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
        "src/ordered/extra.py": (
            'def never_called():\n    return 1\n\n\n__all__ = ("never_called",)\n'
        ),
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == refused((
        "src/ordered/extra.py",
        "__all__ would keep its names out of unused; fix: remove __all__, or name a library's public items in an `unused` exception",
    ))


def alias_drift(path: str, imports: str) -> FrozenList[Issue]:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
        path: imports,
    }
    return FrozenList(python_drift(snapshot(project, PYTHON_STANDARDS)))


def alias_issue(path: str, name: str, alias: str) -> tuple[str, str]:
    return (
        path,
        f"`{name} as {alias}` would keep {name} out of unused; fix: import it without `as`, or name a library's public items in an `unused` exception",
    )


def test_a_redundant_alias_in_a_package_s_init_is_drift() -> None:
    path = "src/ordered/__init__.py"
    found = alias_drift(
        path, "from .extra import never_called as never_called\n"
    )
    assert found == refused(alias_issue(path, "never_called", "never_called"))


def test_a_redundant_alias_of_a_module_is_drift() -> None:
    found = alias_drift("src/ordered/extra.py", "import json as json\n")
    assert found == refused(alias_issue("src/ordered/extra.py", "json", "json"))


def test_a_renaming_alias_in_a_package_s_init_is_refused() -> None:
    path = "src/ordered/__init__.py"
    found = alias_drift(path, "from .extra import never_called as nc\n")
    assert found == refused(alias_issue(path, "never_called", "nc"))


def test_a_renaming_alias_of_a_module_in_a_package_s_init_is_refused() -> None:
    found = alias_drift("__init__.py", "import json as encoding\n")
    assert found == refused(alias_issue("__init__.py", "json", "encoding"))


def test_a_renaming_alias_a_package_s_init_reads_is_not_drift() -> None:
    found = alias_drift(
        "src/ordered/__init__.py",
        (
            "from collections.abc import Set as AbstractSet\n\n\n"
            "class Ordered(AbstractSet[int]):\n    pass\n"
        ),
    )
    assert found == refused()


def test_a_renaming_alias_outside_a_package_s_init_is_not_drift() -> None:
    for path in ("src/ordered/extra.py", "src/ordered/not__init__.py"):
        found = alias_drift(path, "import json as encoding\n")
        assert found == refused()


def test_python_drift_ignores_layers_when_the_standard_has_none() -> None:
    standards = {"python/pyproject.toml": "", "python/conftest.py": ""}
    assert (
        tuple(python_drift(snapshot({"pyproject.toml": ""}, standards))) == ()
    )


def test_python_profiles_merge_across_conftests() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "a/conftest.py": WEAK_CONFTEST,
        "b/conftest.py": STANDARD_CONFTEST,
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == ()


def test_hypothesis_profiles() -> None:
    text = (
        "settings.register_profile('a', max_examples=3, deadline=None)\n"
        "settings.register_profile('b', deadline=None)\n"
        "settings.register_profile(name, max_examples=4)\n"
        "settings.register_profile('c', max_examples=n)\n"
        "settings.register_profile(1, max_examples=5)\n"
        "settings.register_profile()\n"
        "register_profile('d', max_examples=6)\n"
        "other.thing('e', max_examples=7)\n"
    )
    assert hypothesis_profiles(text) == {"a": 3}
    assert hypothesis_profiles(None) == {}


STANDARD_CARGO = """
[lints.rust]
unsafe_code = "deny"
warnings = "forbid"
[lints.clippy]
all = { level = "deny", priority = -1 }
"""
STANDARD_CLIPPY = """
disallowed-types = [{ path = "core::cell::Cell", reason = "x" }, { path = "a::B" }]
disallowed-methods = [{ path = "a::f" }]
"""
RUST_STANDARDS = FrozenOrderedDict({
    "rust/Cargo.fragment.toml": STANDARD_CARGO,
    "rust/clippy.toml": STANDARD_CLIPPY,
})


def test_rust_project_matching_the_standard_has_no_drift() -> None:
    project = {
        "Cargo.toml": STANDARD_CARGO,
        "clippy.toml": STANDARD_CLIPPY,
        ".cargo/config.toml": '[env]\nPROPTEST_CASES = "16"\n',
    }
    assert tuple(rust_drift(snapshot(project, RUST_STANDARDS))) == ()


def test_rust_project_without_config_has_no_drift() -> None:
    assert tuple(rust_drift(snapshot({}, RUST_STANDARDS))) == ()


def test_rust_project_that_weakens_every_check() -> None:
    project = {
        "Cargo.toml": """
[workspace.lints.rust]
unsafe_code = "warn"
warnings = "deny"
unused = "allow"
missing_docs = "deny"
[workspace.lints.clippy]
all = "deny"
pedantic = { level = "warn" }
""",
        ".clippy.toml": 'disallowed-types = [{ path = "a::B" }]\n',
        ".cargo/mutants.toml": 'exclude_globs = ["x"]\nexclude_re = ["y"]\nexamine_globs = ["z"]\nexamine_re = ["w"]\n',
        ".cargo/config.toml": '[env]\nPROPTEST_CASES = { value = "15" }\n',
    }
    found = tuple(rust_drift(snapshot(project, RUST_STANDARDS)))
    assert found == issues(
        (
            "Cargo.toml",
            "lints.rust.unsafe_code",
            "lints.rust.unsafe_code is weaker than `deny`; fix: set it to `deny`",
        ),
        (
            "Cargo.toml",
            "lints.rust.warnings",
            "lints.rust.warnings is weaker than `forbid`; fix: set it to `forbid`",
        ),
        (
            "Cargo.toml",
            "lints.rust.unused",
            "lints.rust.unused relaxes a lint; fix: remove it",
        ),
        (
            "Cargo.toml",
            "lints.clippy.pedantic",
            "lints.clippy.pedantic relaxes a lint; fix: remove it",
        ),
        (
            "clippy.toml",
            "disallowed-types:core::cell::Cell",
            "disallowed-types lacks `core::cell::Cell`; fix: add `core::cell::Cell` to disallowed-types",
        ),
        (
            "clippy.toml",
            "disallowed-methods:a::f",
            "disallowed-methods lacks `a::f`; fix: add `a::f` to disallowed-methods",
        ),
        (
            ".cargo/mutants.toml",
            "mutants.exclude_globs",
            "mutants.exclude_globs hides code from checks; fix: remove mutants.exclude_globs",
        ),
        (
            ".cargo/mutants.toml",
            "mutants.exclude_re",
            "mutants.exclude_re hides code from checks; fix: remove mutants.exclude_re",
        ),
        (
            ".cargo/mutants.toml",
            "mutants.examine_globs",
            "mutants.examine_globs hides code from checks; fix: remove mutants.examine_globs",
        ),
        (
            ".cargo/mutants.toml",
            "mutants.examine_re",
            "mutants.examine_re hides code from checks; fix: remove mutants.examine_re",
        ),
        (
            ".cargo/config.toml",
            "env.PROPTEST_CASES",
            "PROPTEST_CASES is below 16; fix: set it to at least 16",
        ),
    )


@pytest.mark.parametrize(
    "config",
    [
        "[profile.default]\nretries = 2\n",
        '[[profile.ci.overrides]]\nfilter = "test(a)"\nretries = 1\n',
    ],
)
def test_rust_nextest_retries_are_drift(config: str) -> None:
    found = tuple(
        rust_drift(snapshot({".config/nextest.toml": config}, RUST_STANDARDS))
    )
    assert found == (
        Issue(
            ".config/nextest.toml",
            (
                "retries hide failing tests; fix: remove them and make each test"
                " deterministic, or, if one can't be, a `flaky` exception naming"
                " it with its reason"
            ),
            "drift:nextest.retries",
        ),
    )
    assert_each_names_the_fix(found)


def test_rust_nextest_config_without_retries_has_no_drift() -> None:
    config = (
        '[profile.default]\nslow-timeout = "60s"\n'
        '[[profile.default.overrides]]\nfilter = "test(a)"\nthreads-required = 2\n'
    )
    project = {".config/nextest.toml": config}
    assert tuple(rust_drift(snapshot(project, RUST_STANDARDS))) == ()


def test_rust_prefers_package_lints_and_clippy_toml() -> None:
    project = {
        "Cargo.toml": '[lints.rust]\nunsafe_code = "deny"\nwarnings = "forbid"\n[lints.clippy]\nall = "forbid"\n[workspace.lints.rust]\nunsafe_code = "allow"\n',
        "clippy.toml": STANDARD_CLIPPY,
        ".clippy.toml": "",
    }
    assert tuple(rust_drift(snapshot(project, RUST_STANDARDS))) == ()


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ('[env]\nPROPTEST_CASES = "8"\n', 8),
        ("[env]\nPROPTEST_CASES = 8\n", 8),
        ('[env]\nPROPTEST_CASES = { value = "9" }\n', 9),
        ("", None),
    ],
)
def test_proptest_cases(config: str, expected: int | None) -> None:
    assert proptest_cases(config) == expected


@pytest.mark.parametrize("value", ['"many"', "-1", "true"])
def test_invalid_proptest_cases(value: str) -> None:
    with pytest.raises(ValueError, match=r"PROPTEST_CASES|CargoConfig"):
        _ = proptest_cases(f"[env]\nPROPTEST_CASES = {value}\n")


STANDARD_OXLINT_SOURCE = """import cloudflare from "@cloudflare/oxlint-config";

export default defineConfig({ extends: [cloudflare] });
"""
EXTENDING = """import standard from "#standards/oxlint";
import { defineConfig } from "oxlint";

export default defineConfig({
	extends: [standard],
	rules: { "react/jsx-max-depth": "error" },
});
"""
OX_PLUGINS = ("typescript", "react", "jsx-a11y")
OX_JS_PLUGINS = FrozenList((
    {"name": "standards", "specifier": "file:///run/oxlint-plugins/index.ts"},
    {"name": "quality", "specifier": "file:///install/quality/index.js"},
))
OX_RESTRICTED_GLOBALS = FrozenList((
    "deny",
    {"name": "process", "message": "ambient"},
    {"name": "fetch", "message": "boundary"},
))
OX_RULES = FrozenOrderedDict({
    "no-bitwise": "deny",
    "no-console": "warn",
    "typescript/no-explicit-any": ["deny", {"fixToUnknown": False}],
    "react/rules-of-hooks": "deny",
    "jsx_a11y/alt-text": "deny",
    "no-magic-numbers": "deny",
    "no-restricted-globals": OX_RESTRICTED_GLOBALS,
    "no-restricted-imports": [
        "deny",
        {"paths": [{"name": "lodash", "message": "x"}, "fs"]},
    ],
})
OX_OVERRIDES = FrozenList((
    {
        "files": ["**/*.test.ts"],
        "env": None,
        "globals": None,
        "plugins": None,
        "rules": {"no-magic-numbers": "allow"},
    },
))
STANDARD_OXLINT: Mapping[str, object] = FrozenOrderedDict({
    "plugins": OX_PLUGINS,
    "jsPlugins": OX_JS_PLUGINS,
    "categories": {"correctness": "deny", "style": "deny"},
    "rules": dict(OX_RULES),
    "overrides": OX_OVERRIDES,
    "options": {"typeAware": True, "respectEslintDisableDirectives": False},
    "ignorePatterns": [],
})
STANDARD_TSCONFIG = json.dumps({
    "compilerOptions": {"strict": True, "noImplicitAny": True, "target": "x"}
})
STANDARD_STRYKER = json.dumps({
    "thresholds": {"break": 100},
    "mutate": ["src/**", "!src/**/*.test.ts"],
})
TYPESCRIPT_STANDARDS = FrozenOrderedDict({
    "typescript/oxlint.config.ts": STANDARD_OXLINT_SOURCE,
    "typescript/tsconfig.base.json": STANDARD_TSCONFIG,
    "typescript/stryker.config.json": STANDARD_STRYKER,
    "typescript/vitest.config.ts": (
        "const modes = {\n"
        "\tfast: { runs: 10 },\n"
        "\tfull: {runs:1000},\n"
        "\tmutation: { runs: 10, seed: 42 },\n"
        "} as const;\n"
    ),
})
KEPT_RUNS = (
    "fast: { runs: 10 }, full: { runs: 1000 }, mutation: { runs: 10, seed: 42 }"
)
OXLINT = "oxlint.config.ts"
NOT_EXTENDED = (
    OXLINT,
    "extends",
    (
        "oxlint.config.ts doesn't extend the standard's; fix: import it from"
        " `#standards/oxlint` and list it in `extends`"
    ),
)


def oxlint_drift_of(
    source: str, project: Mapping[str, object], *, extends: bool = True
) -> FrozenList[Issue]:
    files = {OXLINT: source, "vitest.config.ts": KEPT_RUNS}
    resolved = {
        OXLINT: json.dumps(dict(project)),
        f"{OXLINT}#inspection": json.dumps({"extendsStandard": extends}),
        "typescript/oxlint.config.ts": json.dumps(dict(STANDARD_OXLINT)),
    }
    return FrozenList(
        typescript_drift(snapshot(files, TYPESCRIPT_STANDARDS, (), resolved))
    )


def test_typescript_project_matching_the_standard_has_no_drift() -> None:
    project = {
        OXLINT: EXTENDING,
        "tsconfig.json": json.dumps({
            "compilerOptions": {"noImplicitAny": True}
        }),
        "stryker.config.json": STANDARD_STRYKER,
        "knip.json": json.dumps({"entry": ["src/cli.ts!"]}),
        "vitest.config.ts": KEPT_RUNS,
    }
    resolved = {
        OXLINT: json.dumps(dict(STANDARD_OXLINT)),
        "typescript/oxlint.config.ts": json.dumps(dict(STANDARD_OXLINT)),
    }
    files = (*project, "src/cli.ts")
    found = typescript_drift(
        snapshot(project, TYPESCRIPT_STANDARDS, files, resolved)
    )
    assert tuple(found) == ()


def test_an_oxlint_config_that_only_adds_or_raises_rules_has_no_drift() -> None:
    raised = dict(STANDARD_OXLINT) | {
        "plugins": [*OX_PLUGINS, "promise"],
        "jsPlugins": [
            *OX_JS_PLUGINS,
            {"name": "local", "specifier": "file:///project/local.ts"},
        ],
        "categories": {"correctness": "deny", "style": "deny", "perf": "deny"},
        "rules": dict(OX_RULES)
        | {
            "no-console": "deny",
            "react/jsx-max-depth": ["deny", {"max": 3}],
            "nursery-rule": "allow",
            "no-restricted-globals": [
                *OX_RESTRICTED_GLOBALS,
                {"name": "window", "message": "x"},
            ],
        },
        "overrides": [
            *OX_OVERRIDES,
            {
                "files": ["src/**"],
                "rules": {"no-console": "deny", "nursery-rule": "allow"},
            },
        ],
    }
    assert oxlint_drift_of(EXTENDING, raised) == ()


def test_an_oxlint_config_that_weakens_every_check() -> None:
    weak = {
        "plugins": ["typescript"],
        "jsPlugins": [
            {"name": "quality", "specifier": "file:///install/quality/index.js"}
        ],
        "categories": {"style": "warn"},
        "rules": {
            "no-bitwise": "warn",
            "no-console": "warn",
            "typescript/no-explicit-any": ["allow", {"fixToUnknown": False}],
            "no-magic-numbers": "deny",
            "no-restricted-globals": ["deny", "process"],
            "no-restricted-imports": ["deny", {"paths": ["fs"]}],
        },
        "overrides": [
            *OX_OVERRIDES,
            {"files": ["src/**", "lib/**"], "rules": {"no-bitwise": "allow"}},
            {"files": ["x/**"], "rules": {"no-bitwise": "deny"}},
        ],
        "options": {
            "typeAware": False,
            "respectEslintDisableDirectives": False,
        },
        "ignorePatterns": ["gen/**"],
    }
    restricted = "rules.eslint/no-restricted"
    assert oxlint_drift_of(
        STANDARD_OXLINT_SOURCE + "\n", weak, extends=False
    ) == issues(
        NOT_EXTENDED,
        (
            OXLINT,
            "categories.correctness",
            "categories.correctness is `off`, weaker than `deny`; fix: set it to `deny`",
        ),
        (
            OXLINT,
            "categories.style",
            "categories.style is `warn`, weaker than `deny`; fix: set it to `deny`",
        ),
        (
            OXLINT,
            "rules.eslint/no-bitwise",
            "rules.eslint/no-bitwise is `warn`, weaker than `deny`; fix: set it to `deny`",
        ),
        (
            OXLINT,
            "rules.typescript/no-explicit-any",
            "rules.typescript/no-explicit-any is `allow`, weaker than `deny`; fix: set it to `deny`",
        ),
        (
            OXLINT,
            "rules.react-hooks/rules-of-hooks",
            "rules.react-hooks/rules-of-hooks is `off`, weaker than `deny`; fix: set it to `deny`",
        ),
        (
            OXLINT,
            "rules.jsx-a11y/alt-text",
            "rules.jsx-a11y/alt-text is `off`, weaker than `deny`; fix: set it to `deny`",
        ),
        (
            OXLINT,
            "jsPlugins:standards",
            "jsPlugins lacks `standards`; fix: add `standards` to jsPlugins",
        ),
        (
            OXLINT,
            f"{restricted}-globals:fetch",
            f"{restricted}-globals lacks `fetch`; fix: add `fetch` to {restricted}-globals",
        ),
        (
            OXLINT,
            f"{restricted}-imports:lodash",
            f"{restricted}-imports lacks `lodash`; fix: add `lodash` to {restricted}-imports",
        ),
        (
            OXLINT,
            "overrides.src/**,lib/**.eslint/no-bitwise",
            "override for src/**,lib/** sets eslint/no-bitwise to `allow`; fix: remove eslint/no-bitwise from that override",
        ),
        (
            OXLINT,
            "options.typeAware",
            "options.typeAware is `false`, not `true`; fix: set it to `true`",
        ),
        (
            OXLINT,
            "ignorePatterns:gen/**",
            "ignorePatterns adds `gen/**`; fix: remove `gen/**` from ignorePatterns",
        ),
    )


def resolved_drift(
    standard: Mapping[str, object], project: Mapping[str, object]
) -> FrozenList[Issue]:
    files = {OXLINT: EXTENDING, "vitest.config.ts": KEPT_RUNS}
    resolved = {
        OXLINT: json.dumps(dict(project)),
        "typescript/oxlint.config.ts": json.dumps(dict(standard)),
    }
    return FrozenList(
        typescript_drift(snapshot(files, TYPESCRIPT_STANDARDS, (), resolved))
    )


def test_an_oxlint_config_weakening_a_scoped_plugins_rule() -> None:
    found = resolved_drift(
        {"rules": {"@nkzw/no-instanceof": "deny"}},
        {"rules": {"@nkzw/no-instanceof": "allow"}},
    )
    assert found == issues((
        OXLINT,
        "rules.@nkzw/no-instanceof",
        "rules.@nkzw/no-instanceof is `allow`, weaker than `deny`; fix: set it to `deny`",
    ))


def test_a_rule_the_standard_warns_on_is_weakened_by_leaving_it_out() -> None:
    standard = {"rules": {"no-console": "warn", "no-debugger": "off"}}
    assert resolved_drift(standard, {"rules": {}}) == issues((
        OXLINT,
        "rules.eslint/no-console",
        "rules.eslint/no-console is `off`, weaker than `warn`; fix: set it to `warn`",
    ))


def test_an_override_turning_off_a_rule_the_standard_warns_on() -> None:
    standard = {"rules": {"no-console": "warn"}}
    project = standard | {
        "overrides": [{"files": ["src/**"], "rules": {"no-console": "off"}}]
    }
    assert resolved_drift(standard, project) == issues((
        OXLINT,
        "overrides.src/**.eslint/no-console",
        "override for src/** sets eslint/no-console to `off`; fix: remove eslint/no-console from that override",
    ))


def test_a_js_plugin_named_by_its_specifier_alone_must_be_kept() -> None:
    standard = {"jsPlugins": ["standards", {"specifier": "file:///x.ts"}]}
    assert resolved_drift(standard, {"jsPlugins": []}) == issues((
        OXLINT,
        "jsPlugins:standards",
        "jsPlugins lacks `standards`; fix: add `standards` to jsPlugins",
    ))


def test_the_standard_s_own_ignore_patterns_are_no_drift() -> None:
    config = {"ignorePatterns": ["dist/**"]}
    assert resolved_drift(config, config) == ()


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ("no-bitwise", "eslint/no-bitwise"),
        ("jsx_a11y/alt-text", "jsx-a11y/alt-text"),
        ("react/rules-of-hooks", "react-hooks/rules-of-hooks"),
        ("react/jsx-max-depth", "react/jsx-max-depth"),
        ("local/exhaustive-deps", "local/exhaustive-deps"),
        ("jsx_a11y/local/alt-text", "jsx_a11y/local/alt-text"),
    ],
)
def test_a_rule_is_named_as_oxlint_prints_it(rule: str, expected: str) -> None:
    assert printed(rule) == expected


def test_the_standard_oxlint_config_itself_has_no_drift() -> None:
    assert oxlint_drift_of(STANDARD_OXLINT_SOURCE, STANDARD_OXLINT) == ()


def test_an_oxlint_config_importing_the_standard_must_extend_it() -> None:
    source = (
        'import standard from "#standards/oxlint";\n'
        'import other from "./other.ts";\n\n'
        "export default { extends: [other], rules: standard.rules };\n"
    )
    assert oxlint_drift_of(source, STANDARD_OXLINT, extends=False) == issues(
        NOT_EXTENDED
    )


def test_an_unresolved_oxlint_config_has_no_evidence_of_drift() -> None:
    project = {OXLINT: "export default {};\n", "vitest.config.ts": KEPT_RUNS}
    found = typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    assert tuple(found) == ()


def test_a_project_without_a_vitest_config_runs_the_standard_s() -> None:
    assert tuple(typescript_drift(snapshot({}, TYPESCRIPT_STANDARDS))) == ()


def test_a_vite_config_without_the_modes_runs_fewer_cases() -> None:
    project = {"vite.config.ts": "export default { test: {} };\n"}
    found = tuple(typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS)))
    assert found == issues(
        (
            "vite.config.ts",
            "arbitrary.fast",
            "arbitrary `fast` runs fewer than 10 cases; fix: set its runs to at least 10",
        ),
        (
            "vite.config.ts",
            "arbitrary.full",
            "arbitrary `full` runs fewer than 1000 cases; fix: set its runs to at least 1000",
        ),
        (
            "vite.config.ts",
            "arbitrary.mutation",
            "arbitrary `mutation` runs fewer than 10 cases; fix: set its runs to at least 10",
        ),
    )


def test_typescript_project_that_weakens_every_check() -> None:
    project = {
        "tsconfig.json": json.dumps({
            "compilerOptions": {
                "strict": False,
                "noImplicitAny": False,
                "target": False,
            }
        }),
        "stryker.config.json": json.dumps({
            "thresholds": {"break": 80},
            "mutate": ["src/**", "!src/**/*.test.ts", "!src/skip.ts", "lib/**"],
        }),
        "knip.jsonc": json.dumps({
            "ignore": ["dist/**", "gen/**"],
            "ignoreDependencies": "lodash",
            "other": ["x"],
        }),
        "vitest.config.ts": (
            "fast: { runs: 9 }, full: { runs: 5000 }, mutation: { runs: 10 }"
        ),
    }
    found = tuple(typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS)))
    assert found == issues(
        (
            "tsconfig.json",
            "compilerOptions.strict",
            "compilerOptions.strict is false; fix: set it to true",
        ),
        (
            "tsconfig.json",
            "compilerOptions.noImplicitAny",
            "compilerOptions.noImplicitAny is false; fix: set it to true",
        ),
        (
            "stryker.config.json",
            "thresholds.break",
            "thresholds.break is below 100; fix: set it to at least 100",
        ),
        (
            "stryker.config.json",
            "mutate:!src/skip.ts",
            "mutate adds `!src/skip.ts`; fix: remove `!src/skip.ts` from mutate",
        ),
        (
            "vitest.config.ts",
            "arbitrary.fast",
            "arbitrary `fast` runs fewer than 10 cases; fix: set its runs to at least 10",
        ),
    ) + refused(
        (
            "knip.jsonc",
            "ignore sets `dist/**`, which takes files out of the dead-code checks; fix: remove it, or, if they must stay out, an `unused` exception for them with its reason",
        ),
        (
            "knip.jsonc",
            "ignore sets `gen/**`, which takes files out of the dead-code checks; fix: remove it, or, if they must stay out, an `unused` exception for them with its reason",
        ),
        (
            "knip.jsonc",
            "ignoreDependencies sets `lodash`, which takes files out of the dead-code checks; fix: remove it, or, if they must stay out, an `unused` exception for them with its reason",
        ),
        (
            "knip.jsonc",
            "other sets `x`, which takes files out of the dead-code checks; fix: remove it, or, if they must stay out, an `unused` exception for them with its reason",
        ),
    )


def test_typescript_strict_off_without_a_standard_flag() -> None:
    standards = dict(TYPESCRIPT_STANDARDS) | {
        "typescript/tsconfig.base.json": json.dumps({"compilerOptions": {}})
    }
    project = {
        "tsconfig.json": json.dumps({"compilerOptions": {"strict": False}}),
        "vitest.config.ts": KEPT_RUNS,
    }
    assert tuple(typescript_drift(snapshot(project, standards))) == issues((
        "tsconfig.json",
        "compilerOptions.strict",
        "compilerOptions.strict is false; fix: set it to true",
    ))


def test_missing_stryker_threshold_reports_drift() -> None:
    project = {"stryker.config.json": '{"mutate": []}'}
    found = typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    assert tuple(found) == issues((
        "stryker.config.json",
        "thresholds.break",
        "thresholds.break is below 100; fix: set it to at least 100",
    ))


@pytest.mark.parametrize("side", ["project", "standard"])
def test_invalid_stryker_threshold_fails_to_decode(side: str) -> None:
    malformed = '{"thresholds": {"break": "100"}}'
    standard = dict(TYPESCRIPT_STANDARDS)
    project = {"stryker.config.json": STANDARD_STRYKER}
    if side == "project":
        project.update({"stryker.config.json": malformed})
    else:
        standard.update({"typescript/stryker.config.json": malformed})
    with pytest.raises(InvalidInputError, match=r".+"):
        _ = tuple(typescript_drift(snapshot(project, standard)))


def test_compiler_flags_in_a_commented_tsconfig_are_checked() -> None:
    project = {
        "tsconfig.json": '{// settings\n"compilerOptions":{"strict":false,},}'
    }
    found = typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    assert tuple(found) == issues((
        "tsconfig.json",
        "compilerOptions.strict",
        "compilerOptions.strict is false; fix: set it to true",
    ))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "fast: { runs: 12 }, full: {runs:3, seed: 1}",
            {"fast": 12, "full": 3},
        ),
        ("mutation: { seed: 42, runs: 4 }", {"mutation": 4}),
        ("fast: { seed: 4 }, full: 3", {}),
        ("", {}),
    ],
)
def test_vitest_runs(text: str, expected: Mapping[str, int]) -> None:
    assert vitest_runs(text) == expected


def test_rust_lint_missing_from_the_project() -> None:
    standards = RUST_STANDARDS | {
        "rust/Cargo.fragment.toml": '[lints.rust]\nunsafe_code = "warn"\n'
    }
    project = {"Cargo.toml": '[lints.rust]\nother = "deny"\nwild = "warn"\n'}
    assert tuple(rust_drift(snapshot(project, standards))) == issues(
        (
            "Cargo.toml",
            "lints.rust.unsafe_code",
            "lints.rust.unsafe_code is weaker than `warn`; fix: set it to `warn`",
        ),
        (
            "Cargo.toml",
            "lints.rust.wild",
            "lints.rust.wild relaxes a lint; fix: remove it",
        ),
    )


def test_rust_clippy_toml_is_checked() -> None:
    project = {"clippy.toml": 'disallowed-methods = [{ path = "a::f" }]\n'}
    assert tuple(rust_drift(snapshot(project, RUST_STANDARDS))) == issues(
        (
            "clippy.toml",
            "disallowed-types:core::cell::Cell",
            "disallowed-types lacks `core::cell::Cell`; fix: add `core::cell::Cell` to disallowed-types",
        ),
        (
            "clippy.toml",
            "disallowed-types:a::B",
            "disallowed-types lacks `a::B`; fix: add `a::B` to disallowed-types",
        ),
    )


def test_typescript_knip_json_is_checked() -> None:
    project = {
        "knip.json": json.dumps({"ignore": ["gen/**"]}),
        "vitest.config.ts": KEPT_RUNS,
    }
    found = typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    assert tuple(found) == refused((
        "knip.json",
        "ignore sets `gen/**`, which takes files out of the dead-code checks; fix: remove it, or, if they must stay out, an `unused` exception for them with its reason",
    ))


DOC_LINTS_ALLOWED = """
[lints.clippy]
pedantic = { level = "deny", priority = -1 }
missing_errors_doc = "allow"
missing_panics_doc = "allow"
"""
DOC_LINT_STANDARDS = RUST_STANDARDS | {
    "rust/Cargo.fragment.toml": DOC_LINTS_ALLOWED
}


@pytest.mark.parametrize(
    "setting",
    [
        "",
        'missing_errors_doc = "deny"',
        'missing_errors_doc = { level = "warn" }',
        'missing_errors_doc = { level = "allow", priority = -2 }',
    ],
)
def test_rust_lint_the_standard_allows_is_drift_when_stricter(
    setting: str,
) -> None:
    project = {
        "Cargo.toml": DOC_LINTS_ALLOWED.replace(
            'missing_errors_doc = "allow"', setting
        )
    }
    assert tuple(rust_drift(snapshot(project, DOC_LINT_STANDARDS))) == issues((
        "Cargo.toml",
        "lints.clippy.missing_errors_doc",
        "lints.clippy.missing_errors_doc is stricter than the standard's `allow`; fix: set it to `allow`, at a priority no lower than any stricter entry",
    ))


def test_rust_project_allowing_the_doc_lints_has_no_drift() -> None:
    project = {"Cargo.toml": DOC_LINTS_ALLOWED}
    assert tuple(rust_drift(snapshot(project, DOC_LINT_STANDARDS))) == ()


@pytest.mark.parametrize(
    ("stage", "config", "setting"),
    [
        ("project", {"rules": {"no-console": "mistyped"}}, "rules.no-console"),
        ("standard", {"categories": {"style": "mistyped"}}, "categories.style"),
        (
            "project",
            {
                "overrides": [
                    {"files": ["src/**"], "rules": {"no-console": ["mistyped"]}}
                ]
            },
            r"overrides\[0\].rules.no-console",
        ),
    ],
)
def test_oxlint_rejects_an_unknown_severity_naming_its_setting(
    stage: str, config: Mapping[str, object], setting: str
) -> None:
    inspection = {"extendsStandard": True, stage: [config]}
    resolved = {f"{OXLINT}#inspection": json.dumps(inspection)}
    path = OXLINT if stage == "project" else f"typescript/{OXLINT}"
    with pytest.raises(ValueError, match=f"^{path}: {setting}"):
        _ = tuple(
            typescript_drift(
                snapshot(
                    {OXLINT: EXTENDING}, TYPESCRIPT_STANDARDS, (), resolved
                )
            )
        )


@pytest.mark.parametrize(
    ("project", "expected"),
    [
        ("[tool.ruff]\nline-length = 100\n", ()),
        (
            '[tool.ruff]\nline-length = 100\n[tool.ruff.lint.per-file-ignores]\n"t/**" = ["S101"]\n',
            (
                (
                    "pyproject.toml",
                    "tool.ruff.lint.per-file-ignores.t/**:S101",
                    "tool.ruff.lint.per-file-ignores.t/** adds `S101`; fix: remove `S101` from tool.ruff.lint.per-file-ignores.t/**",
                ),
            ),
        ),
    ],
)
def test_ruff_settings_either_side_leaves_out_are_empty(
    project: str, expected: Sequence[tuple[str, str, str]]
) -> None:
    standards = {"python/pyproject.toml": "[tool.ruff]\nline-length = 88\n"}
    found = python_drift(snapshot({"pyproject.toml": project}, standards))
    assert tuple(found) == issues(*expected)


def test_a_malformed_python_standard_is_named() -> None:
    standards = {"python/pyproject.toml": "[tool.ruff]\npreview = 1\n"}
    with pytest.raises(InvalidInputError, match=r"python/pyproject\.toml"):
        _ = tuple(python_drift(snapshot({"pyproject.toml": ""}, standards)))


def test_a_pyw_script_s_all_and_aliases_are_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
        "tools/run.pyw": "import os as os\n__all__ = ()\n",
    }
    found = python_drift(snapshot(project, PYTHON_STANDARDS))
    assert tuple(issue.path for issue in found) == (
        "tools/run.pyw",
        "tools/run.pyw",
    )


@pytest.mark.parametrize(
    ("lints", "drifted"),
    [
        (
            (
                'pedantic = { level = "deny", priority = 1 }\n'
                'missing_errors_doc = "allow"\nmissing_panics_doc = "allow"\n'
            ),
            (
                "lints.clippy.missing_errors_doc",
                "lints.clippy.missing_panics_doc",
            ),
        ),
        (
            (
                'pedantic = { level = "deny", priority = -1 }\n'
                'missing_errors_doc = "allow"\n'
                'missing_panics_doc = { level = "allow", priority = 1 }\n'
            ),
            (),
        ),
    ],
)
def test_an_allowed_lint_is_overridden_only_by_a_stricter_later_entry(
    lints: str, drifted: Sequence[str]
) -> None:
    project = {"Cargo.toml": f"[lints.clippy]\n{lints}"}
    found = rust_drift(snapshot(project, DOC_LINT_STANDARDS))
    assert tuple(issue.rule.removeprefix("drift:") for issue in found) == (
        drifted
    )


def test_a_rust_project_without_the_standard_s_files_has_no_drift() -> None:
    project = {
        "Cargo.toml": '[lints.rust]\nunsafe_code = "deny"\n',
        "clippy.toml": 'disallowed-methods = [{ path = "a::f" }]\n',
    }
    assert tuple(rust_drift(snapshot(project, {}))) == ()


def test_a_clippy_toml_lacking_a_standard_macro_is_drift() -> None:
    standards = RUST_STANDARDS | {
        "rust/clippy.toml": 'disallowed-macros = [{ path = "std::dbg" }]\n'
    }
    project = {"clippy.toml": ""}
    assert tuple(rust_drift(snapshot(project, standards))) == issues((
        "clippy.toml",
        "disallowed-macros:std::dbg",
        "disallowed-macros lacks `std::dbg`; fix: add `std::dbg` to disallowed-macros",
    ))


def test_a_pnpm_workspace_is_refused() -> None:
    files = ("package.json", "pnpm-workspace.yaml")
    found = typescript_drift(snapshot({}, TYPESCRIPT_STANDARDS, files))
    assert tuple(found) == refused((
        "pnpm-workspace.yaml",
        (
            "declares pnpm workspaces, which knip reads in place of package.json's,"
            " though the standard is npm-only; fix: remove it, and list the"
            " workspaces in package.json"
        ),
    ))


def test_a_strict_flag_that_is_no_boolean_is_refused() -> None:
    standards = dict(TYPESCRIPT_STANDARDS) | {
        "typescript/tsconfig.base.json": json.dumps({"compilerOptions": {}})
    }
    project = {"tsconfig.json": json.dumps({"compilerOptions": {"strict": 1}})}
    with pytest.raises(
        InvalidInputError,
        match=r"^tsconfig.json: compilerOptions.strict must be a boolean$",
    ):
        _ = tuple(typescript_drift(snapshot(project, standards)))


def test_an_oxlint_config_without_a_resolved_standard_is_held_to_none() -> None:
    files = {OXLINT: EXTENDING, "vitest.config.ts": KEPT_RUNS}
    resolved = {OXLINT: json.dumps({"rules": {"no-console": "allow"}})}
    found = typescript_drift(
        snapshot(files, TYPESCRIPT_STANDARDS, (), resolved)
    )
    assert tuple(found) == ()


@pytest.mark.parametrize("side", [OXLINT, f"typescript/{OXLINT}"])
def test_a_resolved_oxlint_config_with_an_unknown_severity_is_named(
    side: str,
) -> None:
    files = {OXLINT: EXTENDING, "vitest.config.ts": KEPT_RUNS}
    resolved = {OXLINT: "{}", f"typescript/{OXLINT}": "{}"} | {
        side: json.dumps({"rules": {"no-console": "loud"}})
    }
    with pytest.raises(InvalidInputError, match=f"^{side}: rules.no-console"):
        _ = tuple(
            typescript_drift(
                snapshot(files, TYPESCRIPT_STANDARDS, (), resolved)
            )
        )


def test_ruff_lists_one_side_leaves_out_are_empty() -> None:
    standards = {"python/pyproject.toml": '[tool.ruff.lint]\nselect = ["E"]\n'}
    project = {"pyproject.toml": '[tool.ruff.lint]\nignore = ["D"]\n'}
    assert tuple(python_drift(snapshot(project, standards))) == issues(
        (
            "pyproject.toml",
            "tool.ruff.lint.select:E",
            "tool.ruff.lint.select lacks `E`; fix: add `E` to tool.ruff.lint.select",
        ),
        (
            "pyproject.toml",
            "tool.ruff.lint.ignore:D",
            "tool.ruff.lint.ignore adds `D`; fix: remove `D` from tool.ruff.lint.ignore",
        ),
    )
