import re

import pytest
from checks.base.values import required
from ordered.types import FrozenList, FrozenOrderedSet
lazy from checks.base.values import Finding, Outcome

from tests.behaviours import (
    BANNED,
    BEHAVIOURS,
    BROWSER_GLOBAL,
    CROSSINGS,
    EFFECT_CLASSES,
    EFFECTFUL_PATHS,
    EXCEPTED,
    FOLDER,
    HOOKED_PATH,
    INDEXED_SOURCE,
    KINDS_OF_RULE,
    LOCAL_ROOT,
    MAIN,
    NODE_IMPORTS,
    PLAIN,
    PRIVATE_PATH,
    PURITY,
    REACT_PLUGINS,
    READ,
    SEPARATE_SOURCE,
    SHARED_SOURCE,
    SPELLED_HOOKS,
    STANDARDS_RULES,
    TAGGED_PATH,
    TEST_CALLS,
    TESTED_PATH,
    THICK,
    TOGGLED_PATH,
    UI_BANS,
    UI_EVERYWHERE,
    UI_EXTRA,
    UNDATA,
    UNEXCEPTED,
    UNTYPED,
    UNTYPED_CJS,
)
from tests.cases import laid
from tests.judges import JUDGES, judged

CASING = "packages/core/src/casing.ts"
NAMED_HELPER = "packages/core/test/named.ts"
CORE_MANIFEST = "packages/core/package.json"


def outcome(name: str, unit: str = "") -> Outcome:
    case = required(BEHAVIOURS, name)
    judge = required(JUDGES, unit) if unit else judged
    return judge(case, laid(case))


def finding_line(finding: Finding) -> str:
    place = (
        f"{finding.path}:{finding.line}: "
        if finding.line
        else f"{finding.path}: "
        if finding.path
        else ""
    )
    return f"{place}{finding.message} [{finding.rule}]"


def shown(found: Outcome) -> str:
    return "".join(
        f"{line}\n"
        for line in (*found.lines, *map(finding_line, found.findings))
    )


def passes(found: Outcome) -> bool:
    return found.status == 0


def lines_naming(found: Outcome, path: str) -> FrozenList[str]:
    return FrozenList(line for line in found.lines if f"{path}:" in line)


def names(found: Outcome, path: str, name: str) -> bool:
    return any(
        finding.path == path and f"`{name}`" in finding.message
        for finding in found.findings
    )


def test_an_export_only_a_test_imports_fails_unused_naming_it() -> None:
    found = outcome("only-a-test-imports")
    assert not passes(found)
    assert names(found, CASING, "lower")


def test_an_export_an_entry_also_imports_passes_unused() -> None:
    found = outcome("an-entry-imports")
    assert passes(found), shown(found)


def test_a_test_helper_no_test_imports_fails_unused_tests_naming_it() -> None:
    found = outcome("helper-unimported")
    assert not passes(found)
    assert NAMED_HELPER in shown(found)


def test_unused_tests_honours_an_unused_exception() -> None:
    assert passes(outcome("helper-excepted", "exceptions"))
    assert passes(outcome("helper-excepted")), shown(outcome("helper-excepted"))


def test_a_script_running_an_unlisted_binary_fails_unused_tests_naming_it() -> (
    None
):
    found = outcome("unlisted-binary")
    assert not passes(found)
    assert names(found, "package.json", "wasm-pack")


def test_an_unused_exception_naming_a_binary_on_package_json_covers_it() -> (
    None
):
    assert passes(outcome("binary-excepted", "exceptions"))
    found = outcome("binary-excepted")
    assert passes(found), shown(found)


def test_a_name_on_package_json_that_matches_no_knip_finding_fails_as_stale() -> (
    None
):
    found = outcome("stale-name")
    text = shown(found)
    assert not passes(found)
    assert (
        f"exceptions.toml ({CORE_MANIFEST}): unused name `cargo` matches no"
        " finding; fix: remove it from `names`"
    ) in text
    assert "`wasm-pack`" not in text
    assert "Unlisted binaries" not in text


@pytest.mark.parametrize("unused_package", [False, True])
def test_knip_checks_the_dependencies_of_the_fallback_stryker_config(
    *, unused_package: bool
) -> None:
    found = outcome(
        "fallback-stryker-unused" if unused_package else "fallback-stryker"
    )
    text = shown(found)
    assert passes(found) is not unused_package, text
    assert "@stryker-mutator/" not in text
    assert ("picocolors" in text) is unused_package


def test_a_test_helper_a_test_imports_passes_unused() -> None:
    found = outcome("helper-imported")
    assert passes(found), shown(found)


def test_a_default_entry_nothing_declares_fails_unused() -> None:
    found = outcome("default-entry")
    assert not passes(found)
    assert any(finding.path == "src/extra.ts" for finding in found.findings)


def test_a_declared_entry_keeps_its_file_and_imports() -> None:
    assert passes(outcome("declared-entry", "exceptions"))
    found = outcome("declared-entry")
    assert passes(found), shown(found)


def test_an_exports_pattern_leaves_an_unimported_file_s_exports_in_unused() -> (
    None
):
    found = outcome("exports-pattern")
    assert not passes(found)
    for name in ("upper", "lower"):
        assert names(found, CASING, name), name


def test_an_unimported_vue_file_fails_unused() -> None:
    found = outcome("unimported-vue")
    assert not passes(found)
    assert "packages/ui/src/Dead.vue" in shown(found)


def test_an_unused_exception_drops_findings_only_in_its_path() -> None:
    assert passes(outcome("generated-excepted", "exceptions"))
    found = outcome("generated-excepted")
    assert not passes(found)
    assert names(found, "packages/core/src/core.ts", "spare")
    assert "stale" not in shown(found)


def test_an_unused_dev_dependency_fails_only_unused_tests() -> None:
    tests = outcome("dev-dependency-tests")
    assert not passes(tests)
    assert "left-pad" in shown(tests)
    assert passes(outcome("dev-dependency")), shown(outcome("dev-dependency"))


def test_knip_reports_an_unused_exception_after_its_finding_is_removed() -> (
    None
):
    found = outcome("stale-unused-exception")
    assert not passes(found)
    assert "exceptions.toml (packages/core/src/index.ts, unused)" in shown(
        found
    )


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("misformatted-ts", "packages/core/src/tabbed.ts"),
        ("unsorted-package-json", CORE_MANIFEST),
    ],
)
def test_a_misformatted_file_fails_format_naming_it(
    name: str, path: str
) -> None:
    found = outcome(name)
    assert not passes(found)
    assert path in shown(found)


def test_a_break_of_each_kind_of_rule_fails_lint_naming_the_rule() -> None:
    found = outcome("kinds-of-rule")
    text = shown(found)
    assert not passes(found)
    assert len(found.findings) == len(KINDS_OF_RULE)
    for path, rule, _ in KINDS_OF_RULE:
        assert "\n".join(found.lines).count(rule) == 1, rule
        assert path in text, path


def test_a_break_of_each_standards_rule_fails_lint_naming_the_rule() -> None:
    found = outcome("standards-rules")
    assert not passes(found)
    for path, rule, _ in STANDARDS_RULES:
        assert "\n".join(found.lines).count(rule) == 1, rule
        assert path in shown(found), path


def test_a_plain_class_fails_lint_and_an_effect_class_passes() -> None:
    found = outcome("plain-class")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count("standards(no-plain-class)") == 1
    assert PLAIN in lines
    for path in EFFECT_CLASSES:
        assert path not in lines, lines


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "loose"])
def test_boolean_assertions_require_strict_matchers(*, strict: bool) -> None:
    found = outcome("strict-booleans" if strict else "loose-booleans")
    assert passes(found) is strict, shown(found)
    if not strict:
        assert (
            "\n".join(found.lines).count(
                "vitest(prefer-strict-boolean-matchers)"
            )
            == 2
        )


@pytest.mark.parametrize("shown_values", [True, False], ids=["shown", "hidden"])
def test_assertions_show_the_values_they_compare(*, shown_values: bool) -> None:
    found = outcome("shown-values" if shown_values else "hidden-values")
    assert passes(found) is shown_values, shown(found)
    if not shown_values:
        assert (
            "\n".join(found.lines).count("vitest(prefer-equality-matcher)") == 2
        )


def test_only_the_effect_discriminator_allows_a_leading_underscore() -> None:
    found = outcome("leading-underscore")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count("eslint(no-underscore-dangle)") == 1
    assert PRIVATE_PATH in lines
    assert TAGGED_PATH not in lines


def test_effect_adapters_combinators_and_entry_calls_pass_lint() -> None:
    found = outcome("effect-adapters")
    assert passes(found), shown(found)


def test_test_file_top_level_calls_still_require_a_hook() -> None:
    found = outcome("test-hooks")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count("vitest(require-hook)") == len(TEST_CALLS)
    for path in TEST_CALLS:
        assert path in lines


def test_a_break_of_each_react_and_jsx_plugin_fails_lint_naming_the_rule() -> (
    None
):
    found = outcome("react-plugins")
    lines = "\n".join(found.lines)
    assert not passes(found)
    for path, rule, _ in REACT_PLUGINS:
        assert lines.count(rule) == 1, rule
        assert path in lines, path


@pytest.mark.parametrize(
    ("name", "path", "diagnostic"),
    [
        ("floating-effect", "packages/shell/src/floating.ts", "error TS377001"),
        ("plain-type-error", "packages/core/src/mistyped.ts", "error TS2322"),
    ],
)
def test_a_floating_effect_or_a_type_error_fails_types(
    name: str, path: str, diagnostic: str
) -> None:
    found = outcome(name)
    text = shown(found)
    assert not passes(found)
    assert f"{path}(" in text
    assert diagnostic in text


def test_lint_and_types_use_the_standard_compiler_options() -> None:
    lint = outcome("compiler-options-lint")
    assert passes(lint), shown(lint)
    types = outcome("compiler-options-types")
    text = "\n".join(types.lines)
    assert not passes(types)
    assert re.search(rf"{re.escape(INDEXED_SOURCE)}\(.*error TS2322", text)
    assert text.count("error TS377001") == 1


def test_root_members_take_precedence_over_nearer_compiler_configs() -> None:
    lint = outcome("root-members-lint")
    lines = "\n".join(lint.lines)
    assert not passes(lint)
    assert f"{SEPARATE_SOURCE}:4:3:" in lines
    assert "typescript(no-unnecessary-condition)" in lines
    assert f"{INDEXED_SOURCE}:" not in lines
    assert f"{SHARED_SOURCE}:" not in lines
    types = outcome("root-members-types")
    text = "\n".join(types.lines)
    assert not passes(types)
    assert re.search(rf"{re.escape(INDEXED_SOURCE)}\(.*error TS2322", text)
    assert f"{SEPARATE_SOURCE}(" not in text
    assert "error TS2307" not in text


def test_an_async_function_returning_a_promise_unawaited_only_reports_the_async_ban() -> (
    None
):
    found = outcome("async-ban")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert "packages/core/src/returned.ts" in lines
    assert "oxc(no-async-await)" in lines
    assert "require-await" not in lines


@pytest.mark.parametrize(
    ("kind", "finding"),
    [
        ("plugin", "eslint(no-bitwise)"),
        ("scoped-plugin", "@nkzw(no-instanceof)"),
    ],
)
def test_an_exception_clears_its_rule_in_its_file_alone(
    kind: str, finding: str
) -> None:
    assert passes(outcome(f"excepted-{kind}", "exceptions"))
    found = outcome(f"excepted-{kind}")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count(finding) == 1
    assert UNEXCEPTED in lines
    assert EXCEPTED not in lines


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("test", "vitest(consistent-test-it)"),
        ("it", "vitest(no-import-node-test)"),
    ],
)
def test_a_test_not_on_it_of_effect_vitest_fails_lint(
    name: str, rule: str
) -> None:
    found = outcome(f"test-on-{name}")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert rule in lines
    assert TESTED_PATH in lines


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("rule-off", "drift:rules.eslint/no-bitwise"),
        ("not-extending", "drift:extends"),
        ("mentions-standard", "drift:extends"),
        ("untyped-json-off", "drift:rules.standards/no-untyped-json"),
    ],
)
def test_a_weaker_oxlint_config_drifts(name: str, rule: str) -> None:
    found = outcome(f"drift-{name}")
    assert not passes(found)
    assert rule in shown(found)


def test_an_oxlint_config_turning_an_extra_rule_on_passes() -> None:
    drift = outcome("extra-rule-drift")
    assert passes(drift), shown(drift)
    lint = outcome("extra-rule-lint")
    assert passes(lint), shown(lint)


def test_oxlint_drift_names_a_rule_with_unknown_severity() -> None:
    found = outcome("drift-unknown-severity")
    assert not passes(found)
    assert (
        "oxlint.config.ts: rules.no-bitwise has unknown Oxlint severity"
        in shown(found)
    )


def test_failed_oxlint_config_loading_reports_the_failure_without_stale_drift() -> (
    None
):
    found = outcome("missing-plugin")
    text = shown(found)
    assert not passes(found)
    assert "missing-plugin.mjs" in text
    assert "matches no drift" not in text


def test_an_exception_named_as_oxlint_prints_the_rule_clears_it() -> None:
    assert passes(outcome("oxlint-named-exception", "exceptions"))
    lines = "\n".join(outcome("oxlint-named-exception").lines)
    assert HOOKED_PATH in lines
    assert "react-hooks(rules-of-hooks)" not in lines


def test_each_ban_fails_lint_in_every_layer_with_one_finding() -> None:
    found = outcome("bans")
    lines = "\n".join(found.lines)
    assert not passes(found)
    for path, (rule, _) in BANNED.items():
        assert len(lines_naming(found, path)) == 1, path
        assert rule in lines, rule


def test_effect_try_promise_clock_and_random_pass_lint() -> None:
    found = outcome("effectful")
    assert passes(found), shown(found)
    for path in EFFECTFUL_PATHS:
        assert path not in shown(found), path


def test_a_node_import_fails_lint_in_source_config_and_test_files() -> None:
    found = outcome("node-imports")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count("import(no-nodejs-modules)") == len(NODE_IMPORTS)
    for path in NODE_IMPORTS:
        assert path in lines, path


def test_a_core_purity_exception_cannot_allow_a_node_import() -> None:
    found = outcome("purity-not-node")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert "import(no-nodejs-modules)" in lines
    assert READ in lines


def test_a_layer_crossing_fails_lint_naming_the_import() -> None:
    found = outcome("crossings")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count("'@fixture/shell' import is restricted") == 2
    assert lines.count("'@fixture/ui' import is restricted") == 1
    for path in CROSSINGS:
        assert path in lines, path


def restrictions(found: Outcome) -> FrozenList[str]:
    return FrozenList(
        line for line in found.lines if "eslint(no-restricted-imports)" in line
    )


def test_a_local_import_respects_the_targets_nearest_package() -> None:
    found = outcome("local-imports")
    assert not passes(found)
    assert "allowed.ts:" not in "\n".join(found.lines)
    assert FrozenList(sorted(restrictions(found))) == (
        "crossing.ts:1:1: './packages/shell/src/boundary.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        "parent.ts:1:1: './packages/core/../shell/src/boundary.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        "redundant.ts:1:1: '././packages/shell/src/boundary.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
    )


def test_layer_import_rules_keep_the_consumers_import_restrictions() -> None:
    found = outcome("consumer-restrictions")
    assert not passes(found)
    assert FrozenOrderedSet(restrictions(found)) == FrozenOrderedSet((
        f"{FOLDER}/index.test.ts:1:1: './index.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        f"{FOLDER}/path.ts:1:1: './index.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        f"{FOLDER}/private-greeting.ts:1:1: './index.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        f"{FOLDER}/pattern.ts:1:1: './private-greeting.ts' import is restricted from being used by a pattern. [Error/eslint(no-restricted-imports)]",
        f"{FOLDER}/per-file.ts:1:1: './index.ts' import is restricted from being used. [Warning/eslint(no-restricted-imports)]",
        f"{FOLDER}/crossing.ts:1:1: '@fixture/shell' import is restricted from being used by a pattern. [Error/eslint(no-restricted-imports)]",
    ))


def test_a_core_import_beyond_its_allowlist_fails_lint_unless_excepted() -> (
    None
):
    assert passes(outcome("core-allowlist", "exceptions"))
    found = outcome("core-allowlist")
    lines = "\n".join(found.lines)
    assert not passes(found)
    assert lines.count("'effect/Effect' import is restricted") == 1
    assert lines.count("'effect/HashMap' import is restricted") == 1
    assert lines.count("'react' import is restricted") == 1
    assert UNEXCEPTED in lines
    assert EXCEPTED not in lines


def test_a_core_file_may_import_its_packages_own_subpaths() -> None:
    found = outcome("own-subpaths")
    assert passes(found), shown(found)


def test_a_component_with_an_effect_hook_or_a_browser_global_fails_lint() -> (
    None
):
    found = outcome("ui-bans")
    assert not passes(found)
    for path, (rule, _) in UI_BANS.items():
        (line,) = lines_naming(found, path)
        assert rule in line, (rule, line)
    assert TOGGLED_PATH not in shown(found)


def test_an_effect_hook_read_off_the_react_import_fails_lint() -> None:
    found = outcome("spelled-hooks")
    assert not passes(found)
    for path in SPELLED_HOOKS:
        hooks = FrozenList(
            line
            for line in lines_naming(found, path)
            if "standards(no-react-effect-hook)" in line
        )
        assert len(hooks) == 1, (path, shown(found))


def test_an_allowed_react_member_or_a_shadow_is_not_an_effect_hook() -> None:
    lines = "\n".join(outcome("allowed-react").lines)
    assert "standards(no-react-effect-hook)" not in lines
    assert "packages/ui/src/allowed.ts" not in lines


def test_the_bans_of_every_layer_still_fail_lint_in_the_ui() -> None:
    found = outcome("ui-everywhere")
    assert not passes(found)
    for path, (rule, _) in UI_EVERYWHERE.items():
        (line,) = lines_naming(found, path)
        assert rule in line, (rule, line)


def test_a_core_or_shell_file_is_not_held_to_the_ui_bans() -> None:
    found = outcome("titled")
    assert passes(found), shown(found)


def test_a_thick_shell_function_or_component_fails_shell_unless_excepted() -> (
    None
):
    found = outcome("thick")
    text = shown(found)
    assert not passes(found)
    assert len(found.findings) == 2
    for path in THICK:
        assert path in text, path
    assert "`route` makes 3 decisions (limit 2)" in text
    assert "`Badge` makes 3 decisions (limit 2)" in text
    assert passes(outcome("thick-excepted", "exceptions"))
    assert passes(outcome("thick-excepted"))


def test_a_shell_and_ui_over_a_quarter_of_the_decisions_fail_shell_share() -> (
    None
):
    assert passes(outcome("shared-shell"))
    found = outcome("shared")
    assert not passes(found)
    assert "package.json: the shell makes 6 of 20 decisions" in shown(found)
    assert passes(outcome("shared-excepted", "exceptions"))
    excepted = outcome("shared-excepted")
    assert passes(excepted)
    assert "shell makes 6 of 20 decisions" in shown(excepted)


@pytest.mark.parametrize(
    ("name", "path", "first"),
    [
        (
            "run-main-again",
            "packages/shell/again.ts",
            "packages/shell/main.ts:5: packages/shell calls NodeRuntime.runMain 2 times",
        ),
        (
            "create-root-again",
            "packages/ui/src/again.tsx",
            "packages/ui/src/main.tsx:5: packages/ui calls createRoot 2 times",
        ),
    ],
)
def test_a_second_entry_point_fails_entry_naming_each(
    name: str, path: str, first: str
) -> None:
    found = outcome(name)
    text = shown(found)
    assert not passes(found)
    assert first in text
    assert f"{path}:" in text


@pytest.mark.parametrize(
    ("name", "diagnostic"),
    [
        ("no-run-main", "packages/shell requires one NodeRuntime.runMain"),
        ("no-create-root", "packages/ui requires one createRoot"),
    ],
)
def test_an_application_requires_an_entry_point(
    name: str, diagnostic: str
) -> None:
    found = outcome(name)
    assert not passes(found)
    assert diagnostic in shown(found)


def test_two_runtime_starts_on_the_same_line_count_separately() -> None:
    found = outcome("same-line-starts")
    assert not passes(found)
    assert "calls NodeRuntime.runMain 2 times" in shown(found)


def test_a_shell_library_does_not_require_a_runtime() -> None:
    assert passes(outcome("shell-library"))


def test_a_react_root_must_render_the_registry_provider() -> None:
    found = outcome("no-provider")
    assert not passes(found)
    assert "render RegistryProvider" in shown(found)


def test_an_empty_registry_provider_cannot_enable_document() -> None:
    entry = outcome("empty-provider-entry")
    assert not passes(entry)
    assert "render RegistryProvider" in shown(entry)
    lint = outcome("empty-provider-lint")
    assert not passes(lint)
    assert any(
        MAIN in line
        and "document" in line
        and "eslint(no-restricted-properties)" in line
        for line in lint.lines
    )


def test_only_the_mount_file_may_read_document() -> None:
    assert passes(outcome("mount-document-entry"))
    lint = outcome("mount-document-lint")
    assert not passes(lint)
    restricted = FrozenList(
        line for line in lint.lines if "eslint(no-restricted-" in line
    )
    assert len(restricted) == 4
    assert any(MAIN in line and "Date" in line for line in restricted)
    assert any(MAIN in line and "localStorage" in line for line in restricted)
    other = "packages/ui/src/other.ts"
    assert sum(other in line and "document" in line for line in restricted) == 2


def test_a_root_can_render_the_registry_provider_with_create_element() -> None:
    assert passes(outcome("create-element-entry"))
    lint = outcome("create-element-lint")
    assert passes(lint), shown(lint)


def test_a_core_export_that_takes_more_than_data_fails_api_unless_excepted() -> (
    None
):
    found = outcome("undata")
    text = shown(found)
    assert not passes(found)
    assert len(found.findings) == 7
    for path in UNDATA:
        assert path in text, path
    assert "`promised` reaches `Promise`" in text
    assert "`one` reaches `Effect.Effect`" in text
    assert "`Payload` reaches `Uint8Array`" in text
    assert "`Payload` reaches `Error`" in text
    assert passes(outcome("undata-excepted", "exceptions"))
    assert passes(outcome("undata-excepted"))


def test_untyped_json_fails_the_typescript_and_javascript_gate() -> None:
    found = outcome("untyped-json")
    assert not passes(found)
    for path in (UNTYPED, UNTYPED_CJS):
        assert any(
            path in line and "standards(no-untyped-json)" in line
            for line in found.lines
        ), shown(found)


def test_lint_reports_a_purity_exception_after_its_import_is_removed() -> None:
    assert passes(outcome("purity-live"))
    stale = outcome("purity-stale")
    assert not passes(stale)
    assert f"exceptions.toml ({PURITY}, purity:react)" in shown(stale)
    assert passes(outcome("purity-fixed"))


def test_oxlint_uses_the_projects_imports_plugins_and_paths() -> None:
    lint = outcome("local-plugins-lint")
    assert not passes(lint)
    (finding,) = (line for line in lint.lines if "Local lint rule ran." in line)
    assert finding.startswith(f"{LOCAL_ROOT}/selected.ts:"), finding
    drift = outcome("local-plugins-drift")
    text = shown(drift)
    assert not passes(drift)
    assert "drift:ignorePatterns:packages/core/src/ignored.ts" in text
    assert "drift:extends" not in text


def test_oxlint_reports_an_unused_native_disable_as_an_error() -> None:
    found = outcome("unused-disable")
    assert not passes(found)
    assert any(
        "Unused oxlint-disable directive" in line and "[Error/" in line
        for line in found.lines
    ), shown(found)


def test_untyped_lint_audit_uses_the_gate_config() -> None:
    found = outcome("untyped-audit")
    assert passes(found), shown(found)


def test_ui_layer_bans_keep_the_effective_project_override() -> None:
    found = outcome("project-override")
    text = shown(found)
    assert not passes(found)
    assert "Current project ban." in text
    assert "'globalThis.console' is restricted" in text
    assert "a browser global in a component" in text
    assert "Old project ban." not in text
    assert UI_EXTRA in text


def test_a_browser_global_finding_keeps_its_lint_exception_live() -> None:
    live = outcome("browser-global-live")
    assert passes(live), shown(live)
    stale = outcome("browser-global-stale")
    assert not passes(stale)
    assert (
        f"exceptions.toml ({UI_EXTRA}, {BROWSER_GLOBAL}): matches no finding"
        in shown(stale)
    )
