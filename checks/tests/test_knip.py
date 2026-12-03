import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList

from checks.core.schema import JsonValue
from checks.core.tools import request
from checks.core.tools import run as execute
from checks.core.values import Inputs, InvalidInputError, Request, required
from tests.helpers import entry, inputs, parsed_json, ran, reads
lazy from checks.core.values import Outcome


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


WRITTEN = "node_modules/.cache/standards/knip.json"
WRITTEN_TESTS = "node_modules/.cache/standards/knip-tests.json"
TESTS = (
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
    "**/*.test.*",
    "**/*.spec.*",
)


def written(
    run_name: str, path: str, texts: Mapping[str, str]
) -> Mapping[str, object]:
    outcome = run(("knip-config", run_name), inputs(texts))
    assert outcome.lines == (path,)
    return parsed_json(required(outcome.writes, path), dict[str, JsonValue])


def production(texts: Mapping[str, str]) -> Mapping[str, object]:
    return written("production", WRITTEN, texts)


def test_knip_config_reads_the_knip_config_manifest_and_exceptions() -> None:
    assert reads(request(("knip-config",), Inputs())) == Request(
        FrozenList((
            "knip.json",
            "knip.jsonc",
            "package.json",
            "exceptions.toml",
        ))
    )


def test_the_test_files_leave_production_as_ignored_files() -> None:
    assert required(production({}), "ignoreFiles") == [*TESTS]


def test_production_reports_the_unused_exports_of_entry_files() -> None:
    assert required(production({}), "includeEntryExports") is True


def test_the_project_s_config_stays_with_the_test_files_after_its_own() -> None:
    config = {"$schema": "s", "ignoreFiles": ["scripts/**"]}
    assert production({"knip.jsonc": json.dumps(config)}) == {
        **config,
        "ignore": [],
        "workspaces": {".": {"entry": []}},
        "includeEntryExports": True,
        "ignoreFiles": ["scripts/**", *TESTS],
    }


def test_an_unused_exception_s_path_is_ignored_in_production() -> None:
    texts = {
        "knip.json": json.dumps({"ignore": ["dist/**"]}),
        "exceptions.toml": entry("src/generated/**", "unused")
        + entry("src/a.ts", "lint/eslint/no-bitwise")
        + entry("pkg/a.py", "unused")
        + 'names = ["A.b"]\n',
    }
    assert production(texts) == {
        "ignore": ["dist/**", "src/generated/**"],
        "workspaces": {".": {"entry": []}},
        "includeEntryExports": True,
        "ignoreFiles": [*TESTS],
    }


def test_production_enters_each_workspace_only_through_its_declared_files() -> (
    None
):
    config = {
        "entry": ["bin.ts!"],
        "workspaces": {
            ".": {"entry": "tool.ts!"},
            "packages/core": {"entry": ["src/cli.ts!"]},
            "tools/*": {},
        },
    }
    manifest = {"workspaces": ["./packages/*", "apps/*", "!apps/old"]}
    texts = {
        "knip.json": json.dumps(config),
        "package.json": json.dumps(manifest),
    }
    assert required(production(texts), "workspaces") == {
        "packages/*": {"entry": []},
        "apps/*": {"entry": []},
        "packages/core": {"entry": ["src/cli.ts!"]},
        "tools/*": {"entry": []},
        ".": {"entry": ["bin.ts!", "tool.ts!"]},
    }
    assert "entry" not in production(texts)


def test_production_reads_the_workspaces_of_a_manifest_s_packages() -> None:
    manifest = {"workspaces": {"packages": ["packages/*"]}}
    assert required(
        production({"package.json": json.dumps(manifest)}), "workspaces"
    ) == {"packages/*": {"entry": []}, ".": {"entry": []}}


def test_the_tests_run_ignores_the_exceptions_and_keeps_the_test_files() -> (
    None
):
    texts = {
        "knip.json": json.dumps({"entry": ["src/cli.ts"]}),
        "exceptions.toml": entry("test/fixtures/**", "unused"),
    }
    assert written("tests", WRITTEN_TESTS, texts) == {
        "entry": ["src/cli.ts"],
        "ignore": ["test/fixtures/**"],
    }


def named(path: str, names: str) -> str:
    return entry(path, "unused") + f"names = {names}\n"


def ignoring(*names: str) -> Mapping[str, object]:
    return {"ignoreBinaries": [*names], "ignoreDependencies": [*names]}


def test_a_name_on_the_root_package_json_is_ignored_at_the_root() -> None:
    texts = {
        "knip.json": json.dumps({"entry": ["src/cli.ts!"]}),
        "exceptions.toml": named("package.json", '["wasm-pack"]'),
    }
    assert required(production(texts), "workspaces") == {
        ".": {"entry": ["src/cli.ts!"], **ignoring("wasm-pack")}
    }
    assert written("tests", WRITTEN_TESTS, texts) == {
        "ignore": [],
        "workspaces": {
            ".": {"entry": ["src/cli.ts!"], **ignoring("wasm-pack")}
        },
    }


def test_a_name_on_a_workspace_s_package_json_keeps_its_entries() -> None:
    config = {"workspaces": {"packages/*": {"entry": ["src/main.ts!"]}}}
    texts = {
        "knip.json": json.dumps(config),
        "package.json": json.dumps({"workspaces": ["packages/*"]}),
        "exceptions.toml": named("packages/web/package.json", '["wasm-pack"]')
        + named("packages/web/package.json", '["cargo", "wasm-pack"]'),
    }
    ignored = {"entry": ["src/main.ts!"], **ignoring("wasm-pack", "cargo")}
    assert required(production(texts), "workspaces") == {
        "packages/*": {"entry": ["src/main.ts!"]},
        ".": {"entry": []},
        "packages/web": ignored,
    }
    assert required(written("tests", WRITTEN_TESTS, texts), "workspaces") == {
        **required(config, "workspaces"),
        "packages/web": ignored,
    }


CONFIG = "node_modules/.cache/standards/knip-tests.json"


def hint(name: str, workspace: str, key: str) -> str:
    return f"{name:<10} Remove from {CONFIG} → {workspace} → {key}"


HINTS = "\n".join((
    "Unlisted binaries (1)",
    "wasm-pack  packages/web/package.json",
    "Configuration hints (5)",
    hint("cargo", "packages/web", "ignoreDependencies"),
    hint("wasm-pack", "packages/web", "ignoreDependencies"),
    hint("pnpm", "(root)", "ignoreDependencies"),
    hint("cargo", "packages/web", "ignoreBinaries"),
    hint("pnpm", "(root)", "ignoreBinaries"),
))


def test_a_name_knip_ignores_as_neither_finding_is_stale() -> None:
    texts = {
        "exceptions.toml": named(
            "packages/web/package.json", '["cargo", "wasm-pack"]'
        )
        + named("package.json", '["pnpm"]')
    }
    outcome = run(("knip-stale",), inputs(texts, HINTS))
    assert outcome.lines == (
        (
            "exceptions.toml (packages/web/package.json): unused name `cargo`"
            " matches no finding; fix: remove it from `names`"
        ),
        (
            "exceptions.toml (package.json): unused name `pnpm` matches no"
            " finding; fix: remove it from `names`"
        ),
    )


def test_knip_stale_reads_the_exceptions_and_knip_s_output() -> None:
    assert reads(request(("knip-stale",), Inputs())) == Request(
        FrozenList(("exceptions.toml",)), stdin=True
    )


def test_knip_reports_the_invalid_field_from_its_config() -> None:
    with pytest.raises(
        InvalidInputError, match=r"knip.json: Invalid data.*entry"
    ):
        _ = production({"knip.json": '{"entry":false}'})
