import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError, JsonValue, Malformed
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, matches, required
from checks.rules.python import tool_config as python_tool_config
from checks.rules.python.mutmut import (
    MutmutRun,
    judge_mutmut,
    mutant_names,
    mutant_patterns,
    mutmut_outcome,
)
from checks.rules.python.pyproject import Ruff
from checks.rules.python.tool_config import ruff_config, ruff_stale
from checks.rules.repository.tool_config import (
    Finding,
    Swept,
    filter_vulture,
    finding_of,
    items,
    nextest_config,
    pairs_tests,
    run_by_pytest,
    swept_outcome,
    vulture_paths,
)
from checks.rules.typescript import tool_config
from checks.rules.typescript.tool_config import (
    OXLINT_AUDIT,
    OXLINT_AUDIT_IMPORTS,
    OXLINT_IMPORTS,
    OxlintSetup,
    StrykerConfig,
    StrykerFields,
    StrykerSetup,
    file_url,
    oxlint_config,
    oxlint_inspected,
    oxlint_paths,
    stryker_config,
)
from checks.rules.typescript.tool_config import (
    OXLINT_CONFIG as OXLINT_CONFIG_PATH,
)
from tests.helpers import (
    assert_lines_name_the_fix,
    decode_json,
    decode_toml,
    entry,
    excepted,
    lines,
    load,
)
from tests.texts import (
    basedpyright_config,
    layer_maps,
    mutation_exclusions,
    mutmut_run,
    oxlint_read,
    ruff_run,
    stryker_config_of,
)
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.sides import Side


def filter_mutmut(
    ran: MutmutRun, paths: Sequence[str], exceptions: Exceptions
) -> Outcome:
    return mutmut_outcome(judge_mutmut(ran, paths, exceptions))


def swept(
    texts: Mapping[str, str], report: str, side: Side, *paths: str
) -> Outcome:
    ran = Swept(side, FrozenList(paths), report)
    return filter_vulture(ran, texts, excepted(texts))


def oxlint(texts: Mapping[str, str], setup: OxlintSetup) -> Outcome:
    return oxlint_config(setup, oxlint_read(setup, texts), excepted(texts))


def test_basedpyright_preserves_settings_and_resolves_local_imports() -> None:
    path = "standards.toml"
    extra_paths = ["/project/src", "/project"]
    pyproject = """[tool.basedpyright]
typeCheckingMode = "recommended"
extraPaths = ["obsolete"]
reportMissingImports = "error"
executionEnvironments = [{ root = "src", pythonVersion = "3.15" }]
"""
    expected = {
        "typeCheckingMode": "recommended",
        "extraPaths": extra_paths,
        "reportMissingImports": "error",
        "executionEnvironments": [{"root": "src", "pythonVersion": "3.15"}],
    }
    encoded = basedpyright_config(path, pyproject, extra_paths)
    assert decode_json(encoded, dict[str, JsonValue]) == expected


def test_nextest_config_retries_each_flaky_test_once() -> None:
    texts = {
        "exceptions.toml": entry("provider_refresh_*", "flaky")
        + entry("src/a.rs", "api")
        + entry("tests::slow", "flaky")
    }
    assert nextest_config(excepted(texts)) == (
        "[[profile.default.overrides]]",
        'filter = "test(#provider_refresh_*)"',
        "retries = 1",
        "[[profile.default.overrides]]",
        'filter = "test(#tests::slow)"',
        "retries = 1",
    )
    assert nextest_config(load(None)) == ()


def ruff_ignores(texts: Mapping[str, str]) -> Mapping[str, FrozenList[str]]:
    line = ruff_config(excepted(texts).entries)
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
    outcome = oxlint(texts, OxlintSetup("/std/oxlint.config.ts", "/work"))
    written = "node_modules/.cache/standards/oxlint.config.mjs"
    assert lines(outcome) == (written,)
    assert outcome.writes == {written: OXLINT_CONFIG}


def test_oxlint_config_turns_off_a_scoped_plugins_rule() -> None:
    texts = {
        "exceptions.toml": entry("a.ts", "lint/@nkzw/no-instanceof")
        + entry("b.ts", "lint/@scope/plugin/a-rule")
    }
    outcome = oxlint(texts, OxlintSetup("/std/oxlint.config.ts", "/work"))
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
    outcome = oxlint(texts, OxlintSetup("conf/oxlint.config.ts", "C:\\work"))
    (config,) = outcome.writes.values()
    assert (
        'import config from "file:///C:/work/conf/oxlint.config.ts";' in config
    )
    assert '{ files: ["*.ts"], rules: { "eslint/no-var": "off" } },' in config


def test_oxlint_config_imports_the_config_by_an_escaped_file_url() -> None:
    outcome = oxlint({}, OxlintSetup("my std/oxlint.config.ts", "/work"))
    (config,) = outcome.writes.values()
    assert (
        'import config from "file:///work/my%20std/oxlint.config.ts";' in config
    )


def test_oxlint_config_imports_the_standard_named() -> None:
    setup = OxlintSetup(
        "/run/p/oxlint.config.ts", "/work", standard="/run/oxlint.config.ts"
    )
    outcome = oxlint({}, setup)
    (config,) = outcome.writes.values()
    imports = (
        'import config from "file:///run/p/oxlint.config.ts";\n'
        'import standard from "file:///run/oxlint.config.ts";\n'
    )
    assert config.startswith(imports)


def test_oxlint_config_untyped_turns_type_aware_rules_off() -> None:
    outcome = oxlint(
        {}, OxlintSetup("/std/oxlint.config.ts", "/work", untyped=True)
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
    outcome = oxlint(texts, OxlintSetup("/std/oxlint.config.ts", "/work"))
    (config,) = outcome.writes.values()
    override = '{ files: ["src/a.ts"], rules: { "standards/no-module-state": "off" } },'
    assert override in config


def test_filter_mutmut_drops_excepted_modules() -> None:
    texts = {
        "exceptions.toml": entry("src/app/shell.py", "mutation")
        + entry("app/cli/__init__.py", "mutation")
    }
    paths = ("src/app/shell.py", "app/cli/__init__.py", "src/app/core.py")
    metadata = {
        f"mutants/{path}.meta": json.dumps({"exit_code_by_key": {key: 0}})
        for path, key in zip(
            paths,
            (
                "app.shell.x__mutmut_1",
                "app.cli.y__mutmut_2",
                "app.core.z__mutmut_3",
            ),
            strict=True,
        )
    }
    outcome = filter_mutmut(mutmut_run("", metadata), paths, excepted(texts))
    assert lines(outcome) == ("app.core.z__mutmut_3: survived",)
    assert outcome.findings == (
        Reported(
            "mutation", "app.core.z__mutmut_3: survived", "src/app/core.py"
        ),
    )


def test_mutmut_results_come_from_the_exit_codes_mutmut_recorded() -> None:
    path = "src/app/core.py"
    codes = {
        "app.core.x_f__mutmut_1": 0,
        "app.core.x_f__mutmut_2": 1,
        "app.core.x_f__mutmut_3": 3,
        "app.core.x_f__mutmut_4": None,
        "app.core.x_f__mutmut_5": 36,
        "app.core.x_f__mutmut_6": 99,
    }
    metadata = {f"mutants/{path}.meta": json.dumps({"exit_code_by_key": codes})}
    outcome = filter_mutmut(mutmut_run("", metadata), (path,), load(None))
    assert lines(outcome) == (
        "app.core.x_f__mutmut_1: survived",
        "app.core.x_f__mutmut_4: not checked",
        "app.core.x_f__mutmut_5: timeout",
        "app.core.x_f__mutmut_6: suspicious",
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
    outcome = swept(texts, stdin, "sources")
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
    return lines(swept({path: TEST_MODULE}, stdin, "tests", path))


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
    assert lines(swept({path: UNCOLLECTED}, stdin, "tests", path)) == found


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
    assert lines(swept({path: NESTED_TEST_CLASS}, stdin, "tests", path)) == ()


def test_filter_vulture_reads_the_modules_pytest_collects() -> None:
    paths = ("tests/test_a.py", "tests/helpers.py")
    assert vulture_paths(paths, load(None)) == ("tests/test_a.py",)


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
    return swept(texts, stdin, "sources", *read)


def test_filter_vulture_reads_the_files_a_named_exception_covers() -> None:
    texts = {"exceptions.toml": named_entry("src/**", ("A.f",))}
    paths = ("src/a.py", "tests/b.py")
    assert vulture_paths(paths, excepted(texts)) == ("src/a.py",)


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
    assert outcome.findings == tuple(
        Reported("unused", line, "exceptions.toml") for line in lines(outcome)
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
    side: Side, path: str, names: Sequence[str], findings: Sequence[str]
) -> FrozenList[str]:
    texts = {
        "exceptions.toml": named_entry(path, names),
        ORDERED: ORDERED_SOURCE,
        PROBE: PROBE_SOURCE,
    }
    stdin = "".join(f"{finding}\n" for finding in findings)
    return lines(swept(texts, stdin, side, ORDERED, PROBE))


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


def test_stryker_config_wraps_a_config_to_write_a_json_report() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation"),
        "stryker.json": json.dumps({"testRunner": "vitest"}),
    }
    setup = StrykerSetup(
        "stryker.json", "v.ts", "/w", layer_maps({"layers.json": "[]"})
    )
    outcome = stryker_config(
        setup, ("report", "logs/stryker.json"), excepted(texts)
    )
    written = "node_modules/.cache/standards/stryker.config.mjs"
    assert lines(outcome) == (written,)
    assert outcome.writes == {
        written: (
            'import config from "file:///w/stryker.json" with { type: "json" };\n'
            f"{STRYKER_PREAMBLE}"
            '  ? { ...config, mutate: [...mutate, ...["!src/skip.ts"]],'
            ' ...(config?.testRunner === "vitest"'
            ' ? { vitest: { ...config.vitest, configFile: "v.ts" } } : {}),'
            " reporters: [...new Set([...(config?.reporters ??"
            ' schema.properties.reporters.default), "json"])],'
            ' jsonReporter: { fileName: "logs/stryker.json" } }\n'
            "  : config;\n"
        )
    }


STRYKER_PREAMBLE = (
    'import schema from "../../@stryker-mutator/core/schema/stryker-schema.json"'
    ' with { type: "json" };\n'
    "const configured = config?.mutate;\n"
    "const mutate = configured === undefined"
    " ? schema.properties.mutate.default : configured;\n"
    "export default (config === null"
    ' || typeof config === "object") && Array.isArray(mutate)\n'
)


def test_stryker_audit_keeps_excepted_files_and_drops_the_break_threshold() -> (
    None
):
    texts = {"exceptions.toml": entry("src/skip.ts", "mutation")}
    setup = StrykerSetup("stryker.config.mjs", "v.ts", "/w")
    outcome = stryker_config(
        setup, ("audit", "logs/audit.json"), excepted(texts)
    )
    written = "node_modules/.cache/standards/stryker.audit.mjs"
    assert outcome.writes == {
        written: (
            'import config from "file:///w/stryker.config.mjs";\n'
            f"{STRYKER_PREAMBLE}"
            "  ? { ...config, mutate: [...mutate, ...[]],"
            ' reporters: ["json", "standards-mutation-scope"],'
            " appendPlugins: [...(config?.appendPlugins ?? []),"
            ' "./node_modules/.cache/standards/stryker-scope.config.mjs"],'
            " thresholds: { ...config?.thresholds, break: null },"
            ' jsonReporter: { fileName: "logs/audit.json" },'
            " incremental: false }\n"
            "  : config;\n"
        )
    }


def test_ruff_live_selectors_and_stale_entries_follow_checked_paths() -> None:
    texts = {
        "exceptions.toml": (
            entry("src/**", "F")
            + entry("src/a.py", "unused-import")
            + entry("src/a.py", "E501")
            + entry("src/skipped.py", "unused-import")
        )
    }
    found = '[{"code": "F401", "name": "unused-import", "filename": "/work/src/a.py"}]'
    tracked = ("src/a.py", "src/skipped.py")
    ran = ruff_run("/work/src/a.py\n", found, "/work")
    outcome = ruff_stale(ran, tracked, excepted(texts))
    assert outcome.status == 1
    (stale, summary) = outcome.lines
    assert "exceptions.toml (src/a.py, E501)" in stale
    assert summary == "Found 1 issues"
    clean = ruff_stale(
        ruff_run("/work/src/a.py\n", "[]", ""), tracked, load(None)
    )
    assert clean == Outcome()


def test_vulture_stale_broad_entries_require_a_completed_scope() -> None:
    texts = {
        "exceptions.toml": entry("src/**", "unused")
        + entry("src/a.py", "unused")
        + entry("**/*.py", "unused"),
        "src/a.py": "def live():\n    return 1\n",
        "tests/test_a.py": "def test_live():\n    live()\n",
    }
    paths = ("src/a.py", "tests/test_a.py")
    live = "src/a.py:1: unused function 'live' (60% confidence)\n"
    assert lines(swept(texts, live, "sources", *paths)) == ()
    found = lines(swept(texts, "", "sources", *paths))
    first, second = found
    assert "exceptions.toml (src/**, unused)" in first
    assert "exceptions.toml (src/a.py, unused)" in second


def test_mutmut_findings_name_the_file_mutmut_mutated() -> None:
    path = "pkg/main.py"
    texts = {
        f"mutants/{path}.meta": '{"exit_code_by_key": {"pkg.main.x__mutmut_1": 0}}'
    }
    outcome = filter_mutmut(mutmut_run("", texts), (path,), load(None))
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
        )
    }
    paths = (path, "pkg/skipped.py")

    def mutated(code: int | None) -> Outcome:
        meta = json.dumps({"exit_code_by_key": {"pkg.main.x__mutmut_1": code}})
        found = {**texts, f"mutants/{path}.meta": meta}
        return filter_mutmut(mutmut_run("", found), paths, excepted(found))

    assert mutated(0).lines == ()
    stale = mutated(1)
    (line,) = stale.lines
    assert line.startswith(f"exceptions.toml ({path}, mutation):")
    assert stale.findings == (Reported("mutation", line, "exceptions.toml"),)
    assert mutated(None).lines == ()


LAYER_MAP = json.dumps([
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
])
OUTER = (
    "!packages/shell/main.ts",
    "!packages/ui/src/view.tsx",
    "!packages/ui/src/my view.tsx",
)


def test_mutation_skips_the_excepted_files_and_the_shell_and_ui() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation")
        + entry("src/a.ts", "lint/style/noVar")
    }
    layers = {"layers.json": LAYER_MAP}
    exceptions = excepted(texts)
    assert mutation_exclusions(exceptions, layers, audit=False) == (
        "!src/skip.ts",
        *OUTER,
    )
    assert mutation_exclusions(exceptions, {}, audit=False) == ("!src/skip.ts",)
    assert mutation_exclusions(exceptions, layers, audit=True) == OUTER
    assert mutation_exclusions(load(None), layers, audit=False) == OUTER


def test_mutation_rejects_an_invalid_layer_map() -> None:
    layers = {
        "layers.json": '[{"layer": "Shell", "folder": ".", "path": "src/main.ts"}]'
    }
    with pytest.raises(InvalidInputError, match=r"^layers\.json:"):
        _ = mutation_exclusions(load(None), layers, audit=False)


def test_a_stryker_config_rejects_non_string_globs() -> None:
    with pytest.raises(InvalidInputError, match=r"^stryker\.json: .*mutate"):
        _ = stryker_config_of(
            json.dumps({"mutate": ["src/**", 3]}), path="stryker.json"
        )


MIXED = ("app/core.py", "tests/test_core.py")
UNUSED_F = "app/core.py:5: unused function 'f' (60% confidence)\n"


@pytest.mark.parametrize(
    ("side", "glob", "paired"),
    [
        ("sources", "**", True),
        ("tests", "**", False),
        ("sources", "app/**", False),
    ],
)
def test_sources_pair_with_tests_only_under_an_unused_glob_over_both(
    side: Side, glob: str, *, paired: bool
) -> None:
    entries = load(entry(glob, "unused")).entries
    assert pairs_tests(side, entries, MIXED) is paired


@pytest.mark.parametrize(
    ("report", "other", "paired", "status"),
    [
        ("", None, False, 0),
        ("", None, True, 1),
        ("", FrozenList[str](), True, 0),
        (UNUSED_F, FrozenList[str](), True, 1),
        (UNUSED_F, None, False, 1),
    ],
)
def test_a_sweep_fails_on_findings_or_a_pairing_without_the_other_side(
    report: str, other: FrozenList[str] | None, *, paired: bool, status: int
) -> None:
    ran = Swept("sources", FrozenList(MIXED), report, other)
    outcome = swept_outcome(ran, {}, load(None), paired=paired)
    assert outcome.status == status
    assert len(outcome.lines) == int(bool(report))


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("src/app/core.py", "app.core.x"),
        ("app/core.py", "app.core.x"),
        ("src/app/__init__.py", "app.x"),
        ("tool.pyw", "tool.x"),
    ],
)
def test_a_modules_mutants_are_named_by_its_dotted_path(
    module: str, name: str
) -> None:
    assert mutant_names(module) == (f"{name}_", f"{name}\u01c1")
    assert mutant_patterns((module,)) == (f"{name}_*", f"{name}\u01c1*")


def test_a_missing_stryker_config_reads_as_empty() -> None:
    assert stryker_config_of(None) == StrykerConfig({}, FrozenList(), {}, None)


def test_a_stryker_config_reads_its_globs_vitest_and_break_threshold() -> None:
    text = json.dumps({
        "mutate": ["src/**"],
        "vitest": {"configFile": "v.ts"},
        "thresholds": {"break": 80},
    })
    config = stryker_config_of(text)
    assert config == StrykerConfig(
        decode_json(text, StrykerFields),
        FrozenList(("src/**",)),
        {"configFile": "v.ts"},
        80,
    )


def test_a_malformed_stryker_config_is_named_by_its_default_path() -> None:
    with pytest.raises(InvalidInputError, match=r"^stryker\.config\.json: "):
        _ = tool_config.stryker_config_of(Malformed("bad"))


def test_basedpyright_names_the_standard_it_cannot_read() -> None:
    with pytest.raises(InvalidInputError, match=r"^std\.toml: "):
        _ = python_tool_config.basedpyright_config(
            "std.toml", Malformed("bad"), ()
        )
    with pytest.raises(
        KeyError, match=r"std\.toml: missing tool\.basedpyright"
    ):
        _ = basedpyright_config("std.toml", "", ())


def test_a_file_url_escapes_all_but_a_windows_drive() -> None:
    assert file_url("C:/my std/a:b.ts") == "file:///C:/my%20std/a%3Ab.ts"
    assert file_url("/my std/a:b.ts") == "file:///my%20std/a%3Ab.ts"


def test_the_oxlint_inspection_imports_the_helper_beside_the_standard() -> None:
    setup = OxlintSetup(
        "/p/oxlint.config.ts", "/work", "/run/std/oxlint.config.ts"
    )
    outcome = oxlint_inspected(setup, "/logs/inspection.json")
    wrapper = "/logs/inspection.json.mjs"
    assert lines(outcome) == (wrapper,)
    assert outcome.writes == {
        wrapper: (
            'import config from "file:///p/oxlint.config.ts";\n'
            'import standard from "file:///run/std/oxlint.config.ts";\n'
            "import { inspectConfig } from"
            ' "file:///run/std/oxlint-inspection.config.mjs";\n\n'
            'inspectConfig("/logs/inspection.json", config, standard);\n'
            "export default config;\n"
        )
    }


UI_ROOT = json.dumps({
    "entry": "createRoot",
    "layer": "ui",
    "line": 3,
    "path": "src/main.tsx",
    "root": ".",
    "provider": True,
})
UI_TEXTS = FrozenOrderedDict({
    "package.json": json.dumps({"name": "p", "standards": {"layer": "ui"}}),
    "logs/measure.jsonl": f"{UI_ROOT}\n",
    "exceptions.toml": entry("src/a.tsx", "lint/eslint/no-restricted-globals")
    + entry("src/b.tsx", "lint/eslint/no-bitwise")
    + entry("src/c.tsx", "lint/eslint/no-restricted-imports"),
})
UI_SETUP = OxlintSetup(
    "/std/oxlint.config.ts",
    "/work",
    files=FrozenList(("src/main.tsx",)),
    mounts="logs/measure.jsonl",
)
LAYER_HEAD = """import config from "file:///std/oxlint.config.ts";
import standard from "file:///std/oxlint.config.ts";

export default {
	categories: { correctness: "off" },
	ignorePatterns: config.ignorePatterns,
	options: { respectEslintDisableDirectives: config.options?.respectEslintDisableDirectives ?? standard.options?.respectEslintDisableDirectives },
"""
LAYER_RULES_OFF = (
    (
        '\t\t{ files: ["src/a.tsx"], rules: { "eslint/no-restricted-globals": "off" } },'
    ),
    (
        '\t\t{ files: ["src/c.tsx"], rules: { "eslint/no-restricted-imports": "off" } },'
    ),
)


def layer_overrides(*, audit: bool) -> FrozenList[str]:
    read = oxlint_read(UI_SETUP, UI_TEXTS)
    outcome = oxlint_config(UI_SETUP, read, excepted(UI_TEXTS), audit=audit)
    written = OXLINT_AUDIT_IMPORTS if audit else OXLINT_IMPORTS
    assert lines(outcome) == (
        OXLINT_AUDIT if audit else OXLINT_CONFIG_PATH,
        written,
    )
    head, _, overrides = required(outcome.writes, written).partition(
        "\toverrides: [\n"
    )
    assert head == LAYER_HEAD
    *found, end, close = overrides.splitlines()
    assert (end, close) == ("\t],", "};")
    return FrozenList(found)


def test_oxlint_reads_the_ui_mounts_it_measured() -> None:
    assert oxlint_paths(UI_SETUP) == (
        "logs/measure.jsonl",
        "src/package.json",
        "package.json",
        "src/main.tsx",
    )


def test_a_ui_mount_may_reach_the_document_and_layer_exceptions_hold() -> None:
    _, _, mount, *excepted_rules = layer_overrides(audit=False)
    assert '{"files": ["src/main.tsx"]' in mount
    assert '"name": "document"' not in mount
    assert tuple(excepted_rules) == LAYER_RULES_OFF


def test_an_oxlint_audit_writes_its_own_configs_without_exceptions() -> None:
    found = layer_overrides(audit=True)
    assert len(found) == 3
    assert all('"off" }' not in line for line in found)


def test_items_name_every_binding_by_its_enclosing_scopes() -> None:
    source = (
        "import a.b\n"
        "import c.d as e\n"
        "from f import g\n"
        "class A:\n"
        "    def m(self, z):\n"
        "        self.y = z\n"
        "        print(z)\n"
    )
    assert items(source) == (
        "A",
        "a",
        "e",
        "g",
        "A.m",
        "A.m.self",
        "A.m.z",
        "A.m.y",
    )
    assert items("class A: x = 1\n") == ("A", "A.x")


SOURCE = "class A:\n    def f(self):\n        pass\n"
UNUSED_METHOD = "unused method 'f' (60% confidence)"


@pytest.mark.parametrize(
    ("line", "texts", "found"),
    [
        (
            f"a\\b.py:2: {UNUSED_METHOD}",
            {"a/b.py": SOURCE},
            ("a/b.py", "method", "A.f", 2, UNUSED_METHOD),
        ),
        (
            f"a.py:2: {UNUSED_METHOD}",
            {},
            ("a.py", "method", "f", 2, UNUSED_METHOD),
        ),
        (
            f"a.py:x: {UNUSED_METHOD}",
            {},
            ("a.py", "method", "f", None, UNUSED_METHOD),
        ),
        ("a.py:2:'f'", {}, ("a.py", "", "f", 2, "'f'")),
        (
            "a.py:2: unused function 'f' (see 'g': 1)",
            {},
            ("a.py", "function", "f", 2, "unused function 'f' (see 'g': 1)"),
        ),
    ],
)
def test_a_vulture_line_parses_into_a_finding(
    line: str,
    texts: Mapping[str, str],
    found: tuple[str, str, str, int | None, str],
) -> None:
    assert finding_of(line, texts) == Finding(line, *found)


def test_pytest_runs_no_variable() -> None:
    finding = Finding("", "tests/test_a.py", "variable", "test_x")
    assert run_by_pytest(finding) is False


def test_ruff_skips_entries_over_a_file_it_could_not_parse() -> None:
    texts = {
        "exceptions.toml": entry("src/**", "E501") + entry("src/a.py", "ALL")
    }
    found = json.dumps([
        {"code": "F401", "name": "unused-import", "filename": "/work/src/a.py"},
        {"code": "invalid-syntax", "name": None, "filename": "/work/src/b.py"},
    ])
    ran = ruff_run("/work/src/a.py\n/work/src/b.py\n", found, "/work")
    outcome = ruff_stale(ran, ("src/a.py", "src/b.py"), excepted(texts))
    assert outcome == Outcome()
