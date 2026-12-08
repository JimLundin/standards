import json
lazy from collections.abc import Mapping

import pytest
from checks.base.schema import InvalidInputError, Malformed
from checks.base.values import Outcome, required
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import decode_json, entry, excepted, lines, load

from standards_typescript.rules import tool_config
from standards_typescript.rules.tool_config import (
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
from standards_typescript.rules.tool_config import (
    OXLINT_CONFIG as OXLINT_CONFIG_PATH,
)
from tests.texts import (
    layer_maps,
    mutation_exclusions,
    oxlint_read,
    stryker_config_of,
)


def oxlint(texts: Mapping[str, str], setup: OxlintSetup) -> Outcome:
    return oxlint_config(setup, oxlint_read(setup, texts), excepted(texts))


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
        "exceptions.toml": entry("src/a.ts", "lint/standards/no-plain-class")
    }
    outcome = oxlint(texts, OxlintSetup("/std/oxlint.config.ts", "/work"))
    (config,) = outcome.writes.values()
    override = (
        '{ files: ["src/a.ts"], rules: { "standards/no-plain-class": "off" } },'
    )
    assert override in config


def test_stryker_config_wraps_a_config_to_write_a_json_report() -> None:
    texts = {
        "exceptions.toml": entry("src/skip.ts", "mutation"),
        "stryker.json": json.dumps({"testRunner": "vitest"}),
    }
    setup = StrykerSetup(
        "stryker.json",
        "v.ts",
        "/w",
        layer_maps({"layers.json": "[]"}),
        ("packages/b/x.ts",),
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
            "  ? { ...config, mutate:"
            ' [...mutate, ...["!src/skip.ts", "!packages/b/x.ts"]],'
            ' ...(config?.testRunner === "vitest"'
            ' ? { vitest: { ...config.vitest, configFile: "v.ts",'
            " related: false } } : {}),"
            " reporters: [...new Set([...(config?.reporters ??"
            ' schema.properties.reporters.default), "json"])],'
            ' jsonReporter: { fileName: "logs/stryker.json" },'
            ' incrementalFile: "node_modules/.cache/standards/'
            'stryker-incremental.json" }\n'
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
