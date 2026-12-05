import json
lazy from collections.abc import Mapping

import pytest

from checks.base.schema import InvalidInputError, JsonValue
from checks.base.values import Finding, Outcome, required
from checks.rules.typescript import knip
from tests.helpers import decode_json, entry, excepted
from tests.texts import knip_run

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
    outcome = knip_run(knip.KnipSetup(run_name), texts, excepted(texts))
    assert outcome.lines == (path,)
    return decode_json(required(outcome.writes, path), dict[str, JsonValue])


def production(texts: Mapping[str, str]) -> Mapping[str, object]:
    return written("production", WRITTEN, texts)


def test_knip_config_reads_the_knip_config_and_the_manifest() -> None:
    assert knip.FILES == ("knip.json", "knip.jsonc", "package.json")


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


def hint(name: str, workspace: str | None, key: str) -> knip.KnipHint:
    if workspace is None:
        return {"type": key, "identifier": name}
    return {"type": key, "identifier": name, "workspace": workspace}


HINTS = (
    hint("[src/main.ts]", None, "entry-top-level"),
    hint("cargo", "packages/web", "ignoreDependencies"),
    hint("wasm-pack", "packages/web", "ignoreDependencies"),
    hint("pnpm", ".", "ignoreDependencies"),
    hint("cargo", "packages/web", "ignoreBinaries"),
    hint("pnpm", None, "ignoreBinaries"),
)


def test_a_name_knip_ignores_as_neither_finding_is_stale() -> None:
    texts = {
        "exceptions.toml": named(
            "packages/web/package.json", '["cargo", "wasm-pack"]'
        )
        + named("package.json", '["pnpm"]')
    }
    outcome = knip.stale(HINTS, excepted(texts))
    assert outcome.lines == (
        (
            "exceptions.toml (packages/web/package.json): unused name `cargo`"
            " matches no finding; fix: remove it from `names`"
        ),
        (
            "exceptions.toml (package.json): unused name `pnpm` matches no"
            " finding; fix: remove it from `names`"
        ),
        "Found 2 issues",
    )
    assert outcome.status == 1
    assert outcome.findings == (
        Finding(
            "stale-exception",
            (
                "(packages/web/package.json) unused name `cargo` matches no"
                " finding; fix: remove it from `names`"
            ),
            "exceptions.toml",
        ),
        Finding(
            "stale-exception",
            (
                "(package.json) unused name `pnpm` matches no finding; fix:"
                " remove it from `names`"
            ),
            "exceptions.toml",
        ),
    )
    assert knip.stale(HINTS[:2], excepted(texts)) == Outcome()


def test_knip_reports_the_invalid_field_from_its_config() -> None:
    with pytest.raises(
        InvalidInputError, match=r"knip.json: Invalid data.*entry"
    ):
        _ = production({"knip.json": '{"entry":false}'})
