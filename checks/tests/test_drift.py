import json
from dataclasses import replace
from functools import partial
from itertools import starmap
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict
from standards_rust.rules.drift import rust_drift, rust_wanted
from standards_testkit.fixes import assert_each_names_the_fix
from standards_typescript.rules.drift import (
    printed,
    typescript_drift,
    typescript_wanted,
    vitest_runs,
)

from checks.base.exceptions import Issue
from checks.base.schema import InvalidInputError, Records, Wanted
from checks.rules.repository.drift import Snapshot
from tests.texts import proptest_cases, staged


def wanted_of(bare: Snapshot, records: Records) -> FrozenList[Wanted]:
    held = replace(bare, records=records)
    return FrozenList(
        each for want in (rust_wanted, typescript_wanted) for each in want(held)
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
    "packages/rust/config/Cargo.fragment.toml": STANDARD_CARGO,
    "packages/rust/config/clippy.toml": STANDARD_CLIPPY,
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
    "packages/typescript/config/oxlint.config.ts": STANDARD_OXLINT_SOURCE,
    "packages/typescript/config/tsconfig.base.json": STANDARD_TSCONFIG,
    "packages/typescript/config/stryker.config.json": STANDARD_STRYKER,
    "packages/typescript/config/vitest.config.ts": (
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
        "packages/typescript/config/oxlint.config.ts": json.dumps(
            dict(STANDARD_OXLINT)
        ),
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
        "packages/typescript/config/oxlint.config.ts": json.dumps(
            dict(STANDARD_OXLINT)
        ),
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
        "packages/typescript/config/oxlint.config.ts": json.dumps(
            dict(standard)
        ),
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
        "packages/typescript/config/tsconfig.base.json": json.dumps({
            "compilerOptions": {}
        })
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
        standard.update({
            "packages/typescript/config/stryker.config.json": malformed
        })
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
        "packages/rust/config/Cargo.fragment.toml": '[lints.rust]\nunsafe_code = "warn"\n'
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
    "packages/rust/config/Cargo.fragment.toml": DOC_LINTS_ALLOWED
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
    path = (
        OXLINT if stage == "project" else f"packages/typescript/config/{OXLINT}"
    )
    with pytest.raises(ValueError, match=f"^{path}: {setting}"):
        _ = tuple(
            typescript_drift(
                snapshot(
                    {OXLINT: EXTENDING}, TYPESCRIPT_STANDARDS, (), resolved
                )
            )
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
        "packages/rust/config/clippy.toml": 'disallowed-macros = [{ path = "std::dbg" }]\n'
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
        "packages/typescript/config/tsconfig.base.json": json.dumps({
            "compilerOptions": {}
        })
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


@pytest.mark.parametrize(
    "side", [OXLINT, f"packages/typescript/config/{OXLINT}"]
)
def test_a_resolved_oxlint_config_with_an_unknown_severity_is_named(
    side: str,
) -> None:
    files = {OXLINT: EXTENDING, "vitest.config.ts": KEPT_RUNS}
    resolved = {OXLINT: "{}", f"packages/typescript/config/{OXLINT}": "{}"} | {
        side: json.dumps({"rules": {"no-console": "loud"}})
    }
    with pytest.raises(InvalidInputError, match=f"^{side}: rules.no-console"):
        _ = tuple(
            typescript_drift(
                snapshot(files, TYPESCRIPT_STANDARDS, (), resolved)
            )
        )
