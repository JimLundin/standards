import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered import FrozenList

from checks.base.decoding import (
    DecodeError,
    JsonValue,
    decode_json,
    decode_toml,
)
from checks.base.values import Finding as Reported
from checks.base.values import Inputs, Outcome, Request, matches, required
from checks.commands import request, run
from checks.rules.python.pyproject import Ruff
from tests.helpers import assert_lines_name_the_fix, entry, inputs, lines


def test_each_subcommand_requests_exceptions_and_what_it_names() -> None:
    for command in ("ruff-config", "nextest-config", "oxlint-config"):
        assert request((command,), Inputs()) == Request(
            FrozenList(("exceptions.toml",))
        )
    assert request(("globs", "mutation"), Inputs()) == Request(
        FrozenList(("exceptions.toml",))
    )
    for command in ("stryker-mutate", "stryker-config"):
        assert request((command, "x.json", "v.ts"), Inputs()) == Request(
            FrozenList(("exceptions.toml", "x.json", "v.ts"))
        )
    for command in ("filter-mutmut", "filter-vulture"):
        assert request((command,), Inputs()) == Request(
            FrozenList(("exceptions.toml",)), stdin=True
        )


def test_basedpyright_preserves_settings_and_resolves_local_imports() -> None:
    path = "standards.toml"
    extra_paths = ["/project/src", "/project"]
    arguments = ("basedpyright-config", path, *extra_paths)
    assert request(arguments, Inputs()) == Request(FrozenList((path,)))
    texts = {
        path: """[tool.basedpyright]
typeCheckingMode = "recommended"
extraPaths = ["obsolete"]
reportMissingImports = "error"
executionEnvironments = [{ root = "src", pythonVersion = "3.15" }]
"""
    }
    expected = {
        "typeCheckingMode": "recommended",
        "extraPaths": extra_paths,
        "reportMissingImports": "error",
        "executionEnvironments": [{"root": "src", "pythonVersion": "3.15"}],
    }
    (encoded,) = lines(run(arguments, inputs(texts)))
    assert decode_json(encoded, dict[str, JsonValue]) == expected


def test_installed_version_reports_the_named_packages_version() -> None:
    path = "node_modules/vitest/package.json"
    arguments = ("installed-version", path)
    assert request(arguments, Inputs()) == Request(FrozenList((path,)))
    texts = {path: '{"name":"vitest","version":"26.13.1","type":"module"}'}
    assert lines(run(arguments, inputs(texts))) == ("26.13.1",)


def test_nextest_config_retries_each_flaky_test_once() -> None:
    texts = {
        "exceptions.toml": entry("provider_refresh_*", "flaky")
        + entry("src/a.rs", "api")
        + entry("tests::slow", "flaky")
    }
    assert lines(run(("nextest-config",), inputs(texts))) == (
        "[[profile.default.overrides]]",
        'filter = "test(#provider_refresh_*)"',
        "retries = 1",
        "[[profile.default.overrides]]",
        'filter = "test(#tests::slow)"',
        "retries = 1",
    )
    assert lines(run(("nextest-config",), inputs({}))) == ()


def ruff_ignores(texts: Mapping[str, str]) -> Mapping[str, FrozenList[str]]:
    (line,) = lines(run(("ruff-config",), inputs(texts)))
    config = decode_toml(line, Ruff)
    lint = config.get("lint", {})
    ignores = lint.get("extend-per-file-ignores", {})
    return {glob: FrozenList(rules) for glob, rules in ignores.items()}


def test_ruff_config_groups_rules_by_path() -> None:
    texts = {
        "exceptions.toml": entry("a.py", "E501")
        + entry("b.py", "F401")
        + entry("a.py", "T201")
        + entry("a.py", "IMM001")
        + entry("a.py", "unused")
        + entry("a.py", "slop:for-range-len")
        + entry("a.py", "STR001")
    }
    ignores = ruff_ignores(texts)
    assert required(ignores, "a.py") == ("E501", "T201")
    assert required(ignores, "b.py") == ("F401",)


def ignored_in(path: str) -> FrozenList[str]:
    return FrozenList(
        rule
        for glob, rules in ruff_ignores({}).items()
        if matches(path, glob)
        for rule in rules
    )


def test_ruff_config_gives_test_files_the_test_ignores() -> None:
    for path in ("test/helpers.py", "pkg/__tests__/a.py", "conftest.py"):
        assert "assert" in ignored_in(path), path
    assert ignored_in("src/testing.py") == ()


def test_globs() -> None:
    texts = {
        "exceptions.toml": entry("a/**", "unused") + entry("b.py", "mutation")
    }
    assert lines(run(("globs", "mutation"), inputs(texts))) == ('["b.py"]',)
    assert lines(run(("globs", "api"), inputs(texts))) == ("[]",)


OXLINT_CONFIG = """import config from "file:///std/oxlint.config.ts";
import standard from "file:///std/oxlint.config.ts";

export default {
	...config,
	options: { ...standard.options, ...config.options, reportUnusedDisableDirectives: "error" },
	overrides: [
		...(config.overrides ?? []),
		{ files: ["src/b.ts"], rules: { "eslint/no-bitwise": "off" } },
		{ files: ["**/*.test.ts"], rules: { "typescript/no-floating-promises": "off" } },
	],
};
"""


def test_oxlint_config_extends_the_config_with_an_override_per_exception() -> (
    None
):
    texts = {
        "exceptions.toml": entry("src/b.ts", "lint/eslint/no-bitwise")
        + entry("src/c.ts", "mutation")
        + entry("**/*.test.ts", "lint/typescript/no-floating-promises")
    }
    outcome = run(
        ("oxlint-config", "/std/oxlint.config.ts"), inputs(texts, cwd="/work")
    )
    written = "node_modules/.cache/standards/oxlint.config.mjs"
    assert lines(outcome) == (written,)
    assert outcome.writes == {written: OXLINT_CONFIG}


def test_oxlint_config_turns_off_a_scoped_plugins_rule() -> None:
    texts = {
        "exceptions.toml": entry("a.ts", "lint/@nkzw/no-instanceof")
        + entry("b.ts", "lint/@scope/plugin/a-rule")
    }
    outcome = run(
        ("oxlint-config", "/std/oxlint.config.ts"), inputs(texts, cwd="/work")
    )
    (config,) = outcome.writes.values()
    assert (
        '{ files: ["a.ts"], rules: { "@nkzw/no-instanceof": "off" } },'
        in config
    )
    assert (
        '{ files: ["b.ts"], rules: { "@scope/plugin/a-rule": "off" } },'
        in config
    )


def test_oxlint_config_uses_project_relative_globs_on_windows() -> None:
    texts = {"exceptions.toml": entry("*.ts", "lint/eslint/no-var")}
    outcome = run(
        ("oxlint-config", "conf/oxlint.config.ts"),
        inputs(texts, cwd="C:\\work"),
    )
    (config,) = outcome.writes.values()
    assert (
        'import config from "file:///C:/work/conf/oxlint.config.ts";' in config
    )
    assert '{ files: ["*.ts"], rules: { "eslint/no-var": "off" } },' in config


def test_oxlint_config_imports_the_config_by_an_escaped_file_url() -> None:
    outcome = run(
        ("oxlint-config", "my std/oxlint.config.ts"), inputs({}, cwd="/work")
    )
    (config,) = outcome.writes.values()
    assert (
        'import config from "file:///work/my%20std/oxlint.config.ts";' in config
    )


def test_oxlint_config_imports_the_standard_named() -> None:
    outcome = run(
        (
            "oxlint-config",
            "--standard=/run/oxlint.config.ts",
            "/run/p/oxlint.config.ts",
        ),
        inputs({}, cwd="/work"),
    )
    (config,) = outcome.writes.values()
    imports = (
        'import config from "file:///run/p/oxlint.config.ts";\n'
        'import standard from "file:///run/oxlint.config.ts";\n'
    )
    assert config.startswith(imports)


def test_oxlint_config_untyped_turns_type_aware_rules_off() -> None:
    outcome = run(
        ("oxlint-config", "--untyped", "/std/oxlint.config.ts"),
        inputs({}, cwd="/work"),
    )
    (config,) = outcome.writes.values()
    assert config == (
        'import config from "file:///std/oxlint.config.ts";\n'
        'import standard from "file:///std/oxlint.config.ts";\n\n'
        "export default {\n"
        "\t...config,\n"
        "\toptions: { ...standard.options, ...config.options,"
        ' typeAware: false, reportUnusedDisableDirectives: "error" },\n'
        "\toverrides: [\n\t\t...(config.overrides ?? []),\n\t],\n"
        "};\n"
    )


def test_oxlint_config_turns_a_standards_plugin_rule_off() -> None:
    texts = {
        "exceptions.toml": entry("src/a.ts", "lint/standards/no-module-state")
    }
    outcome = run(
        ("oxlint-config", "/std/oxlint.config.ts"), inputs(texts, cwd="/work")
    )
    (config,) = outcome.writes.values()
    override = '{ files: ["src/a.ts"], rules: { "standards/no-module-state": "off" } },'
    assert override in config


def test_filter_mutmut_drops_excepted_modules() -> None:
    texts = {
        "exceptions.toml": entry("src/app/shell.py", "mutation")
        + entry("app/cli/__init__.py", "mutation")
    }
    stdin = (
        "    app.shell.x__mutmut_1: survived\n"
        "app.cli.y__mutmut_2: survived\n"
        "app.core.z__mutmut_3: survived\n"
    )
    outcome = run(("filter-mutmut",), inputs(texts, stdin=stdin))
    assert lines(outcome) == ("app.core.z__mutmut_3: survived",)
    assert outcome.findings == (
        Reported("mutation", "app.core.z__mutmut_3: survived"),
    )


def test_filter_vulture_drops_findings_in_files_excepted_from_unused() -> None:
    texts = {
        "exceptions.toml": entry("app/shell/**", "unused")
        + entry("app/core.py", "mutation")
    }
    stdin = (
        "app/shell/cli.py:3: unused function 'main' (60% confidence)\n"
        "app\\shell\\io.py:9: unused variable 'x' (60% confidence)\n"
        "app/core.py:5: unused function 'f' (60% confidence)\n"
    )
    outcome = run(("filter-vulture",), inputs(texts, stdin=stdin))
    assert lines(outcome) == (
        "app/core.py:5: unused function 'f' (60% confidence)",
    )


TEST_MODULE = """\
def setup_module():
    pass


def test_runs():
    pass


class TestRuns:
    def setup_method(self):
        pass

    def test_runs(self):
        pass


def helper():
    pass
"""
RUN_BY_PYTEST = (
    "1: unused function 'setup_module'",
    "5: unused function 'test_runs'",
    "9: unused class 'TestRuns'",
    "10: unused method 'setup_method'",
    "13: unused method 'test_runs'",
)
HELPER = "17: unused function 'helper'"


def filtered_tests(path: str) -> FrozenList[str]:
    stdin = "".join(
        f"{path}:{finding} (60% confidence)\n"
        for finding in (*RUN_BY_PYTEST, HELPER)
    )
    arguments = ("filter-vulture", "--side=tests", path)
    texts = {path: TEST_MODULE}
    return lines(run(arguments, inputs(texts, stdin=stdin)))


def test_filter_vulture_drops_what_pytest_runs_in_a_test_module() -> None:
    assert filtered_tests("tests/test_a.py") == (
        f"tests/test_a.py:{HELPER} (60% confidence)",
    )


def test_filter_vulture_keeps_test_names_in_a_module_pytest_never_collects() -> (
    None
):
    path = "tests/helpers.py"
    assert filtered_tests(path) == tuple(
        f"{path}:{finding} (60% confidence)"
        for finding in (*RUN_BY_PYTEST, HELPER)
    )


UNCOLLECTED = """\
class Helper:
    def test_method(self):
        pass


def outer():
    def test_inner():
        pass
"""
UNCOLLECTED_FINDINGS = (
    "1: unused class 'Helper'",
    "2: unused method 'test_method'",
    "6: unused function 'outer'",
    "7: unused function 'test_inner'",
)


def test_filter_vulture_keeps_test_names_pytest_never_collects_in_a_test_module() -> (
    None
):
    path = "tests/test_mod.py"
    found = tuple(
        f"{path}:{finding} (60% confidence)" for finding in UNCOLLECTED_FINDINGS
    )
    stdin = "".join(f"{finding}\n" for finding in found)
    arguments = ("filter-vulture", "--side=tests", path)
    texts = {path: UNCOLLECTED}
    assert lines(run(arguments, inputs(texts, stdin=stdin))) == found


NESTED_TEST_CLASS = """\
class TestOuter:
    class TestInner:
        def test_runs(self):
            pass
"""


def test_filter_vulture_drops_a_test_class_pytest_collects_in_a_test_class() -> (
    None
):
    path = "tests/test_nested.py"
    stdin = (
        f"{path}:1: unused class 'TestOuter' (60% confidence)\n"
        f"{path}:2: unused class 'TestInner' (60% confidence)\n"
        f"{path}:3: unused method 'test_runs' (60% confidence)\n"
    )
    arguments = ("filter-vulture", "--side=tests", path)
    texts = {path: NESTED_TEST_CLASS}
    assert lines(run(arguments, inputs(texts, stdin=stdin))) == ()


def test_filter_vulture_requests_the_modules_pytest_collects() -> None:
    arguments = (
        "filter-vulture",
        "--side=tests",
        "tests/test_a.py",
        "tests/helpers.py",
    )
    assert request(arguments, inputs({})) == Request(
        FrozenList(("exceptions.toml", "tests/test_a.py")), stdin=True
    )


ORDERED = "src/ordered/_ordered.py"
ORDERED_SOURCE = """\
class OrderedMapping:
    def keys(self):
        return ()

    @property
    def values(self):
        return ()


def _never_called():
    return 1
"""
KEYS = f"{ORDERED}:2: unused method 'keys' (60% confidence)"
VALUES = f"{ORDERED}:5: unused property 'values' (60% confidence)"
NEVER_CALLED = f"{ORDERED}:10: unused function '_never_called' (60% confidence)"


def named_entry(path: str, names: Sequence[str]) -> str:
    return entry(path, "unused") + f"names = {json.dumps(list(names))}\n"


def filtered(
    names: Sequence[str], findings: Sequence[str], read: Sequence[str]
) -> Outcome:
    texts = {
        "exceptions.toml": named_entry(ORDERED, names),
        ORDERED: ORDERED_SOURCE,
    }
    stdin = "".join(f"{finding}\n" for finding in findings)
    return run(
        ("filter-vulture", "--side=sources", *read), inputs(texts, stdin=stdin)
    )


def test_filter_vulture_requests_the_files_a_named_exception_covers() -> None:
    texts = {"exceptions.toml": named_entry("src/**", ("A.f",))}
    arguments = ("filter-vulture", "--side=sources", "src/a.py", "tests/b.py")
    assert request(arguments, inputs(texts)) == Request(
        FrozenList(("exceptions.toml", "src/a.py")), stdin=True
    )


def test_an_exception_naming_an_item_drops_only_that_items_findings() -> None:
    findings = (KEYS, VALUES, NEVER_CALLED)
    outcome = filtered(("OrderedMapping.keys",), findings, (ORDERED,))
    assert lines(outcome) == (VALUES, NEVER_CALLED)


def test_a_name_qualifies_a_decorated_item_by_its_class() -> None:
    names = ("OrderedMapping.keys", "OrderedMapping.values")
    outcome = filtered(names, (KEYS, VALUES, NEVER_CALLED), (ORDERED,))
    assert lines(outcome) == (NEVER_CALLED,)


def test_an_excepted_name_matching_no_finding_is_reported() -> None:
    names = ("OrderedMapping.keys", "OrderedMapping.items")
    outcome = filtered(names, (KEYS,), (ORDERED,))
    assert lines(outcome) == (
        (
            f"exceptions.toml ({ORDERED}): unused name `OrderedMapping.items`"
            " matches no finding; fix: remove it from `names`"
        ),
    )
    assert_lines_name_the_fix(
        finding
        for _, _, finding in (line.partition(": ") for line in lines(outcome))
    )


def test_names_in_a_file_vulture_did_not_read_are_not_reported() -> None:
    outcome = filtered(("OrderedMapping.items",), (), ("tests/test_a.py",))
    assert lines(outcome) == ()


PROBE = "src/ordered/test_probe.py"
PROBE_SOURCE = """\
from ordered._ordered import OrderedMapping


def test_keys():
    assert OrderedMapping().keys() == ()
"""


def unit(
    side: str, path: str, names: Sequence[str], findings: Sequence[str]
) -> FrozenList[str]:
    texts = {
        "exceptions.toml": named_entry(path, names),
        ORDERED: ORDERED_SOURCE,
        PROBE: PROBE_SOURCE,
    }
    stdin = "".join(f"{finding}\n" for finding in findings)
    arguments = ("filter-vulture", f"--side={side}", ORDERED, PROBE)
    return lines(run(arguments, inputs(texts, stdin=stdin)))


def stale_name(path: str, name: str) -> str:
    return (
        f"exceptions.toml ({path}): unused name `{name}` matches no finding;"
        " fix: remove it from `names`"
    )


BOTH = "src/ordered/*.py"
TESTS_ONLY = "src/ordered/test_*.py"


def test_a_name_is_stale_only_on_the_side_that_holds_its_item() -> None:
    names = ("OrderedMapping.keys",)
    assert unit("sources", BOTH, names, (KEYS,)) == ()
    assert unit("tests", BOTH, names, ()) == ()


def test_a_name_of_an_item_in_a_test_file_is_stale_only_on_the_tests_side() -> (
    None
):
    names = ("test_keys",)
    assert unit("tests", BOTH, names, ()) == (stale_name(BOTH, "test_keys"),)
    assert unit("sources", BOTH, names, ()) == ()


def test_a_name_no_file_defines_is_stale_on_every_side_its_path_covers() -> (
    None
):
    names = ("OrderedMapping.items",)
    stale = (stale_name(BOTH, "OrderedMapping.items"),)
    assert unit("sources", BOTH, names, ()) == stale
    assert unit("tests", BOTH, names, ()) == stale


def test_a_typo_in_an_exception_covering_only_tests_fails_unused_tests() -> (
    None
):
    names = ("test_kyes",)
    stale = (stale_name(TESTS_ONLY, "test_kyes"),)
    assert unit("tests", TESTS_ONLY, names, ()) == stale
    assert unit("sources", TESTS_ONLY, names, ()) == ()


def test_stryker_mutate_adds_excepted_globs() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation"),
        "stryker.json": json.dumps({"mutate": ["src/**"]}),
    }
    assert lines(run(("stryker-mutate", "stryker.json"), inputs(texts))) == (
        "src/**,!src/skip.ts",
    )


def test_stryker_mutate_rejects_non_string_globs() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation"),
        "stryker.json": json.dumps({"mutate": ["src/**", 3]}),
    }
    with pytest.raises(DecodeError, match=r"^stryker\.json: .*mutate"):
        _ = run(("stryker-mutate", "stryker.json"), inputs(texts))


def test_stryker_mutate_is_empty_without_mutation_exceptions() -> None:
    texts = {
        "exceptions.toml": entry("src/a.ts", "lint/style/noVar"),
        "stryker.json": json.dumps({"mutate": ["src/**"]}),
    }
    assert lines(run(("stryker-mutate", "stryker.json"), inputs(texts))) == ()


def test_stryker_config_points_a_copy_at_the_vitest_config() -> None:
    texts = {
        "stryker.json": json.dumps({
            "testRunner": "vitest",
            "mutate": ["src/**"],
            "vitest": {"related": False},
        })
    }
    outcome = run(
        ("stryker-config", "stryker.json", "cache/vitest.config.ts"),
        inputs(texts),
    )
    written = "node_modules/.cache/standards/stryker.config.json"
    assert lines(outcome) == (written,)
    assert decode_json(
        required(outcome.writes, written), dict[str, JsonValue]
    ) == {
        "testRunner": "vitest",
        "mutate": ["src/**"],
        "vitest": {"related": False, "configFile": "cache/vitest.config.ts"},
    }


def test_stryker_config_adds_the_vitest_table_a_config_lacks() -> None:
    texts = {
        "stryker.json": json.dumps({
            "testRunner": "vitest",
            "mutate": ["src/**"],
        })
    }
    outcome = run(("stryker-config", "stryker.json", "v.ts"), inputs(texts))
    (config,) = outcome.writes.values()
    assert decode_json(config, dict[str, JsonValue]) == {
        "testRunner": "vitest",
        "mutate": ["src/**"],
        "vitest": {"configFile": "v.ts"},
    }


def test_stryker_config_wraps_a_config_to_write_a_json_report() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation"),
        "stryker.json": json.dumps({"testRunner": "vitest"}),
    }
    outcome = run(
        (
            "stryker-config",
            "stryker.json",
            "v.ts",
            "layers.json",
            "--report=logs/stryker.json",
        ),
        inputs({**texts, "layers.json": "[]"}),
    )
    written = "node_modules/.cache/standards/stryker.config.mjs"
    assert lines(outcome) == (written,)
    source = required(outcome.writes, written)
    assert 'mutate: [...mutate, ...["!src/skip.ts"]]' in source
    assert '{ ...config.vitest, configFile: "v.ts" }' in source
    assert (
        "reporters: [...new Set([...(config?.reporters ??"
        ' schema.properties.reporters.default), "json"])]'
    ) in source
    assert 'jsonReporter: { fileName: "logs/stryker.json" }' in source


def test_command_runner_does_not_receive_the_vitest_runner_config() -> None:
    texts = {
        "stryker.json": json.dumps({
            "commandRunner": {"command": "vitest run"},
            "mutate": ["rules/**"],
        })
    }
    outcome = run(("stryker-config", "stryker.json", "v.ts"), inputs(texts))
    assert not outcome.writes


def test_globs_lists_the_paths_an_exception_of_the_rule_covers() -> None:
    texts = {
        "exceptions.toml": entry("src/a.py", "PUR001:attrs")
        + entry("src/b.py", "PUR001:other")
    }
    assert lines(run(("globs", "PUR001:attrs.x"), inputs(texts))) == (
        '["src/a.py"]',
    )


def test_stryker_mutate_skips_the_shell_and_ui_files_of_the_layer_map() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation"),
        "stryker.json": json.dumps({"mutate": ["src/**"]}),
        "layers.json": json.dumps([
            {
                "layer": "shell",
                "folder": "packages/shell",
                "path": "packages/shell/main.ts",
            },
            {
                "layer": "core",
                "folder": "packages/core",
                "path": "packages/core/src/index.ts",
            },
            {
                "layer": "ui",
                "folder": "packages/ui",
                "path": "packages/ui/src/view.tsx",
            },
            {
                "layer": "ui",
                "folder": "packages/ui",
                "path": "packages/ui/src/my view.tsx",
            },
        ]),
    }
    assert request(
        ("stryker-mutate", "stryker.json", "layers.json"), Inputs()
    ) == Request(FrozenList(("exceptions.toml", "stryker.json", "layers.json")))
    assert lines(
        run(("stryker-mutate", "stryker.json", "layers.json"), inputs(texts))
    ) == (
        (
            "src/**,!src/skip.ts,!packages/shell/main.ts,"
            "!packages/ui/src/view.tsx,!packages/ui/src/my view.tsx"
        ),
    )
    _ = texts.pop("exceptions.toml")
    assert lines(
        run(("stryker-mutate", "stryker.json", "layers.json"), inputs(texts))
    ) == (
        (
            "src/**,!packages/shell/main.ts,!packages/ui/src/view.tsx,"
            "!packages/ui/src/my view.tsx"
        ),
    )


def test_stryker_mutate_rejects_an_invalid_layer_map() -> None:
    texts = {
        "stryker.json": json.dumps({"mutate": ["src/**"]}),
        "layers.json": '[{"layer": "Shell", "folder": ".", "path": "src/main.ts"}]',
    }
    with pytest.raises(DecodeError, match=r"^layers\.json:"):
        _ = run(
            ("stryker-mutate", "stryker.json", "layers.json"), inputs(texts)
        )


def test_ruff_live_selectors_and_stale_entries_follow_checked_paths() -> None:
    texts = {
        "exceptions.toml": (
            entry("src/**", "F")
            + entry("src/a.py", "unused-import")
            + entry("src/a.py", "E501")
            + entry("src/skipped.py", "unused-import")
        ),
        "files": "/work/src/a.py\n",
    }
    found = '[{"code": "F401", "name": "unused-import", "filename": "/work/src/a.py"}]'
    command = ("ruff-stale", "files", "src/a.py", "src/skipped.py")
    outcome = run(command, inputs(texts, stdin=found, cwd="/work"))
    assert outcome.status == 1
    (stale, summary) = outcome.lines
    assert "exceptions.toml (src/a.py, E501)" in stale
    assert summary == "Found 1 issues"
    clean = run(command, inputs({"files": "/work/src/a.py\n"}, stdin="[]"))
    assert clean.status == 0


def test_vulture_stale_broad_entries_require_a_completed_scope() -> None:
    texts = {
        "exceptions.toml": entry("src/**", "unused")
        + entry("src/a.py", "unused")
        + entry("**/*.py", "unused"),
        "src/a.py": "def live():\n    return 1\n",
        "tests/test_a.py": "def test_live():\n    live()\n",
    }
    command = (
        "filter-vulture",
        "--side=sources",
        "src/a.py",
        "tests/test_a.py",
    )
    live = "src/a.py:1: unused function 'live' (60% confidence)\n"
    assert lines(run(command, inputs(texts, stdin=live))) == ()
    found = lines(run(command, inputs(texts)))
    first, second = found
    assert "exceptions.toml (src/**, unused)" in first
    assert "exceptions.toml (src/a.py, unused)" in second


def test_mutmut_findings_name_the_file_mutmut_mutated() -> None:
    path = "pkg/main.py"
    texts = {
        f"mutants/{path}.meta": '{"exit_code_by_key": {"pkg.main.x__mutmut_1": 0}}'
    }
    found = "\n    pkg.main.x__mutmut_1: survived\n"
    outcome = run(("filter-mutmut", path), inputs(texts, stdin=found))
    assert outcome.findings == (
        Reported("mutation", "pkg.main.x__mutmut_1: survived", path),
    )


def test_mutmut_reports_stale_entries_only_for_completed_mutation_files() -> (
    None
):
    path = "pkg/main.py"
    texts = {
        "exceptions.toml": (
            entry(path, "mutation")
            + entry("pkg/*.py", "mutation")
            + entry("pkg/skipped.py", "mutation")
        ),
        f"mutants/{path}.meta": '{"exit_code_by_key": {"pkg.main.x__mutmut_1": 0}}',
    }
    command = ("filter-mutmut", path, "pkg/skipped.py")
    found = "    pkg.main.x__mutmut_1: survived\n"
    assert run(command, inputs(texts, stdin=found)).lines == ()
    stale = run(command, inputs(texts))
    (line,) = stale.lines
    assert line.startswith(f"exceptions.toml ({path}, mutation):")
    assert stale.findings == (Reported("mutation", line, "exceptions.toml"),)
    unchecked = "    pkg.main.x__mutmut_1: not checked\n"
    assert run(command, inputs(texts, stdin=unchecked)).lines == ()
