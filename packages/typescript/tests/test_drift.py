from json import dumps
from typing import Final
lazy from collections.abc import Mapping

import pytest
from checks.base.values import Outcome
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.drift import Drift, issues, refused
from standards_testkit.helpers import entry, load
from standards_testkit.snapshots import Snapshots
lazy from checks.base.exceptions import Issue

from standards_typescript.rules.drift import (
    oxlint_validate,
    printed,
    typescript_drift,
    typescript_wanted,
    vitest_runs,
)
from standards_typescript.rules.typescript_config import (
    OxlintConfig,
    OxlintInspection,
)
from tests.texts import KINDS

snapshot: Final = Snapshots(kinds=KINDS, want=typescript_wanted)


STANDARD_OXLINT_SOURCE: Final = """import cloudflare from "@cloudflare/oxlint-config";

export default defineConfig({ extends: [cloudflare] });
"""
EXTENDING: Final = """import standard from "#standards/oxlint";
import { defineConfig } from "oxlint";

export default defineConfig({
	extends: [standard],
	rules: { "react/jsx-max-depth": "error" },
});
"""
OX_PLUGINS: Final = ("typescript", "react", "jsx-a11y")
OX_RESTRICTED_GLOBALS: Final = FrozenList((
    "deny",
    {"name": "process", "message": "ambient"},
    {"name": "fetch", "message": "boundary"},
))
OX_RULES: Final = FrozenOrderedDict({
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
OX_OVERRIDES: Final = FrozenList((
    {
        "files": ["**/*.test.ts"],
        "env": None,
        "globals": None,
        "plugins": None,
        "rules": {"no-magic-numbers": "allow"},
    },
))
STANDARD_OXLINT: Final[Mapping[str, object]] = FrozenOrderedDict({
    "plugins": OX_PLUGINS,
    "categories": {"correctness": "deny", "style": "deny"},
    "rules": {**OX_RULES},
    "overrides": OX_OVERRIDES,
    "options": {"typeAware": True, "respectEslintDisableDirectives": False},
    "ignorePatterns": [],
})
STANDARD_TSCONFIG: Final = dumps({
    "compilerOptions": {"strict": True, "noImplicitAny": True, "target": "x"}
})
STANDARD_STRYKER: Final = dumps({"mutate": ["src/**", "!src/**/*.test.ts"]})
TYPESCRIPT_STANDARDS: Final = FrozenOrderedDict({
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
KEPT_RUNS: Final = (
    "fast: { runs: 10 }, full: { runs: 1000 }, mutation: { runs: 10, seed: 42 }"
)
OXLINT: Final = "oxlint.config.ts"
NOT_EXTENDED: Final = Drift(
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
        OXLINT: dumps({**project}),
        f"{OXLINT}#inspection": dumps({"extendsStandard": extends}),
        "packages/typescript/config/oxlint.config.ts": dumps({
            **STANDARD_OXLINT
        }),
    }
    return FrozenList(
        typescript_drift(snapshot(files, TYPESCRIPT_STANDARDS, (), resolved))
    )


def test_typescript_project_matching_the_standard_has_no_drift() -> None:
    project = {
        OXLINT: EXTENDING,
        "tsconfig.json": dumps({"compilerOptions": {"noImplicitAny": True}}),
        "stryker.config.json": STANDARD_STRYKER,
        "knip.json": dumps({"entry": ["src/cli.ts!"]}),
        "vitest.config.ts": KEPT_RUNS,
    }
    resolved = {
        OXLINT: dumps({**STANDARD_OXLINT}),
        "packages/typescript/config/oxlint.config.ts": dumps({
            **STANDARD_OXLINT
        }),
    }
    files = (*project, "src/cli.ts")
    found = typescript_drift(
        snapshot(project, TYPESCRIPT_STANDARDS, files, resolved)
    )
    assert FrozenList(found) == ()


def test_an_oxlint_config_that_only_adds_or_raises_rules_has_no_drift() -> None:
    raised = {**STANDARD_OXLINT} | {
        "plugins": [*OX_PLUGINS, "promise"],
        "categories": {"correctness": "deny", "style": "deny", "perf": "deny"},
        "rules": {**OX_RULES}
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
        Drift(
            OXLINT,
            "categories.correctness",
            "categories.correctness is `off`, weaker than `deny`; fix: set it to `deny`",
        ),
        Drift(
            OXLINT,
            "categories.style",
            "categories.style is `warn`, weaker than `deny`; fix: set it to `deny`",
        ),
        Drift(
            OXLINT,
            "rules.eslint/no-bitwise",
            "rules.eslint/no-bitwise is `warn`, weaker than `deny`; fix: set it to `deny`",
        ),
        Drift(
            OXLINT,
            "rules.typescript/no-explicit-any",
            "rules.typescript/no-explicit-any is `allow`, weaker than `deny`; fix: set it to `deny`",
        ),
        Drift(
            OXLINT,
            "rules.react-hooks/rules-of-hooks",
            "rules.react-hooks/rules-of-hooks is `off`, weaker than `deny`; fix: set it to `deny`",
        ),
        Drift(
            OXLINT,
            "rules.jsx-a11y/alt-text",
            "rules.jsx-a11y/alt-text is `off`, weaker than `deny`; fix: set it to `deny`",
        ),
        Drift(
            OXLINT,
            f"{restricted}-globals:fetch",
            f"{restricted}-globals lacks `fetch`; fix: add `fetch` to {restricted}-globals",
        ),
        Drift(
            OXLINT,
            f"{restricted}-imports:lodash",
            f"{restricted}-imports lacks `lodash`; fix: add `lodash` to {restricted}-imports",
        ),
        Drift(
            OXLINT,
            "overrides.src/**,lib/**.eslint/no-bitwise",
            "override for src/**,lib/** sets eslint/no-bitwise to `allow`; fix: remove eslint/no-bitwise from that override",
        ),
        Drift(
            OXLINT,
            "options.typeAware",
            "options.typeAware is `false`, not `true`; fix: set it to `true`",
        ),
        Drift(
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
        OXLINT: dumps({**project}),
        "packages/typescript/config/oxlint.config.ts": dumps({**standard}),
    }
    return FrozenList(
        typescript_drift(snapshot(files, TYPESCRIPT_STANDARDS, (), resolved))
    )


def test_an_oxlint_config_weakening_a_scoped_plugins_rule() -> None:
    found = resolved_drift(
        {"rules": {"@nkzw/no-instanceof": "deny"}},
        {"rules": {"@nkzw/no-instanceof": "allow"}},
    )
    assert found == issues(
        Drift(
            OXLINT,
            "rules.@nkzw/no-instanceof",
            "rules.@nkzw/no-instanceof is `allow`, weaker than `deny`; fix: set it to `deny`",
        )
    )


def test_a_rule_the_standard_warns_on_is_weakened_by_leaving_it_out() -> None:
    standard = {"rules": {"no-console": "warn", "no-debugger": "off"}}
    assert resolved_drift(standard, {"rules": {}}) == issues(
        Drift(
            OXLINT,
            "rules.eslint/no-console",
            "rules.eslint/no-console is `off`, weaker than `warn`; fix: set it to `warn`",
        )
    )


def test_an_override_turning_off_a_rule_the_standard_warns_on() -> None:
    standard = {"rules": {"no-console": "warn"}}
    project = standard | {
        "overrides": [{"files": ["src/**"], "rules": {"no-console": "off"}}]
    }
    assert resolved_drift(standard, project) == issues(
        Drift(
            OXLINT,
            "overrides.src/**.eslint/no-console",
            "override for src/** sets eslint/no-console to `off`; fix: remove eslint/no-console from that override",
        )
    )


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
    assert FrozenList(found) == ()


def test_a_project_without_a_vitest_config_runs_the_standard_s() -> None:
    assert (
        FrozenList(typescript_drift(snapshot({}, TYPESCRIPT_STANDARDS))) == ()
    )


def test_a_vite_config_without_the_modes_runs_fewer_cases() -> None:
    project = {"vite.config.ts": "export default { test: {} };\n"}
    found = FrozenList(
        typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    )
    assert found == issues(
        Drift(
            "vite.config.ts",
            "arbitrary.fast",
            "arbitrary `fast` runs fewer than 10 cases; fix: set its runs to at least 10",
        ),
        Drift(
            "vite.config.ts",
            "arbitrary.full",
            "arbitrary `full` runs fewer than 1000 cases; fix: set its runs to at least 1000",
        ),
        Drift(
            "vite.config.ts",
            "arbitrary.mutation",
            "arbitrary `mutation` runs fewer than 10 cases; fix: set its runs to at least 10",
        ),
    )


def test_typescript_project_that_weakens_every_check() -> None:
    project = {
        "tsconfig.json": dumps({
            "compilerOptions": {
                "strict": False,
                "noImplicitAny": False,
                "target": False,
            }
        }),
        "stryker.config.json": dumps({
            "mutate": ["src/**", "!src/**/*.test.ts", "!src/skip.ts", "lib/**"]
        }),
        "knip.jsonc": dumps({
            "ignore": ["dist/**", "gen/**"],
            "ignoreDependencies": "lodash",
            "other": ["x"],
        }),
        "vitest.config.ts": (
            "fast: { runs: 9 }, full: { runs: 5000 }, mutation: { runs: 10 }"
        ),
    }
    found = FrozenList(
        typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    )
    assert found == issues(
        Drift(
            "tsconfig.json",
            "compilerOptions.strict",
            "compilerOptions.strict is false; fix: set it to true",
        ),
        Drift(
            "tsconfig.json",
            "compilerOptions.noImplicitAny",
            "compilerOptions.noImplicitAny is false; fix: set it to true",
        ),
        Drift(
            "stryker.config.json",
            "mutate:!src/skip.ts",
            "mutate adds `!src/skip.ts`; fix: remove `!src/skip.ts` from mutate",
        ),
        Drift(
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
    standards = {**TYPESCRIPT_STANDARDS} | {
        "packages/typescript/config/tsconfig.base.json": dumps({
            "compilerOptions": {}
        })
    }
    project = {
        "tsconfig.json": dumps({"compilerOptions": {"strict": False}}),
        "vitest.config.ts": KEPT_RUNS,
    }
    assert FrozenList(typescript_drift(snapshot(project, standards))) == issues(
        Drift(
            "tsconfig.json",
            "compilerOptions.strict",
            "compilerOptions.strict is false; fix: set it to true",
        )
    )


def test_compiler_flags_in_a_commented_tsconfig_are_checked() -> None:
    project = {
        "tsconfig.json": '{// settings\n"compilerOptions":{"strict":false,},}'
    }
    found = typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    assert FrozenList(found) == issues(
        Drift(
            "tsconfig.json",
            "compilerOptions.strict",
            "compilerOptions.strict is false; fix: set it to true",
        )
    )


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


def test_typescript_knip_json_is_checked() -> None:
    project = {
        "knip.json": dumps({"ignore": ["gen/**"]}),
        "vitest.config.ts": KEPT_RUNS,
    }
    found = typescript_drift(snapshot(project, TYPESCRIPT_STANDARDS))
    assert FrozenList(found) == refused((
        "knip.json",
        "ignore sets `gen/**`, which takes files out of the dead-code checks; fix: remove it, or, if they must stay out, an `unused` exception for them with its reason",
    ))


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
            "overrides[0].rules.no-console",
        ),
    ],
)
def test_oxlint_rejects_an_unknown_severity_naming_its_setting(
    stage: str, config: Mapping[str, object], setting: str
) -> None:
    inspection = {"extendsStandard": True, stage: [config]}
    resolved = {f"{OXLINT}#inspection": dumps(inspection)}
    path = (
        OXLINT if stage == "project" else f"packages/typescript/config/{OXLINT}"
    )
    found = typescript_drift(
        snapshot({OXLINT: EXTENDING}, TYPESCRIPT_STANDARDS, (), resolved)
    )
    assert FrozenList(
        (issue.path, issue.message.startswith(f"{setting} has unknown"))
        for issue in found
        if "Oxlint severity" in issue.message
    ) == ((path, True),)


def test_a_pnpm_workspace_is_refused() -> None:
    files = ("package.json", "pnpm-workspace.yaml")
    found = typescript_drift(snapshot({}, TYPESCRIPT_STANDARDS, files))
    assert FrozenList(found) == refused((
        "pnpm-workspace.yaml",
        (
            "declares pnpm workspaces, which knip reads in place of package.json's,"
            " though the standard is npm-only; fix: remove it, and list the"
            " workspaces in package.json"
        ),
    ))


def test_a_strict_flag_that_is_no_boolean_is_refused() -> None:
    standards = {**TYPESCRIPT_STANDARDS} | {
        "packages/typescript/config/tsconfig.base.json": dumps({
            "compilerOptions": {}
        })
    }
    project = {"tsconfig.json": dumps({"compilerOptions": {"strict": 1}})}
    found = typescript_drift(snapshot(project, standards))
    assert FrozenList(found) == refused((
        "tsconfig.json",
        "compilerOptions.strict must be a boolean; fix: set it to true or false",
    ))


def test_an_oxlint_config_without_a_resolved_standard_is_held_to_none() -> None:
    files = {OXLINT: EXTENDING, "vitest.config.ts": KEPT_RUNS}
    resolved = {OXLINT: dumps({"rules": {"no-console": "allow"}})}
    found = typescript_drift(
        snapshot(files, TYPESCRIPT_STANDARDS, (), resolved)
    )
    assert FrozenList(found) == ()


@pytest.mark.parametrize(
    "side", [OXLINT, f"packages/typescript/config/{OXLINT}"]
)
def test_a_resolved_oxlint_config_with_an_unknown_severity_is_named(
    side: str,
) -> None:
    files = {OXLINT: EXTENDING, "vitest.config.ts": KEPT_RUNS}
    resolved = {OXLINT: "{}", f"packages/typescript/config/{OXLINT}": "{}"} | {
        side: dumps({"rules": {"no-console": "loud"}})
    }
    found = typescript_drift(
        snapshot(files, TYPESCRIPT_STANDARDS, (), resolved)
    )
    assert FrozenList(found) == refused((
        side,
        (
            "rules.no-console has unknown Oxlint severity in 'loud'; fix: set"
            " it to one of off, allow, warn, error, deny"
        ),
    ))


EXTENDS: Final = (
    "oxlint.config.ts: oxlint.config.ts doesn't extend the standard's; fix:"
)


def test_oxlint_validate_fails_a_config_that_extends_no_standard() -> None:
    outcome = oxlint_validate(
        OxlintInspection(extends_standard=False), exceptions=load(None)
    )
    assert outcome.status == 1
    (line,) = outcome.lines
    assert line.startswith(EXTENDS)


def test_oxlint_validate_passes_an_excepted_or_extending_config() -> None:
    excepted = load(entry("oxlint.config.ts", rule="drift:extends"))
    clean = Outcome(lines=FrozenList(), status=0)
    assert (
        oxlint_validate(
            OxlintInspection(extends_standard=False), exceptions=excepted
        )
        == clean
    )
    assert (
        oxlint_validate(
            OxlintInspection(extends_standard=True), exceptions=load(None)
        )
        == clean
    )


def test_oxlint_validate_names_the_standard_config_holding_a_bad_severity() -> (
    None
):
    bad = OxlintConfig(categories=FrozenOrderedDict({"style": "loud"}))
    inspection = OxlintInspection(extends_standard=True, standard=(bad,))
    outcome = oxlint_validate(inspection, exceptions=load(None))
    assert outcome.status == 1
    (line,) = outcome.lines
    assert line.startswith(
        "packages/typescript/config/oxlint.config.ts: categories.style"
    )


def test_oxlint_validate_holds_only_to_an_exception_for_its_rule_and_file() -> (
    None
):
    unextended = OxlintInspection(extends_standard=False)
    for exceptions in (
        entry("oxlint.config.ts", rule="drift:other"),
        entry("other.config.ts", rule="drift:extends"),
    ):
        outcome = oxlint_validate(unextended, exceptions=load(exceptions))
        assert outcome.status == 1
