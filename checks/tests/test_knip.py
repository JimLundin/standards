import json
lazy from collections.abc import Mapping

from ordered import FrozenList

from checks.core.tools import request, run
from checks.core.values import Inputs, Request, parse_json
from tests.helpers import entry, inputs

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
    return parse_json(outcome.writes[path])


def production(texts: Mapping[str, str]) -> Mapping[str, object]:
    return written("production", WRITTEN, texts)


def test_knip_config_reads_the_knip_config_manifest_and_exceptions() -> None:
    assert request(("knip-config",), Inputs()) == Request(
        FrozenList((
            "knip.json",
            "knip.jsonc",
            "package.json",
            "exceptions.toml",
        ))
    )


def test_the_test_files_leave_production_as_ignored_files() -> None:
    assert production({})["ignoreFiles"] == [*TESTS]


def test_production_reports_the_unused_exports_of_entry_files() -> None:
    assert production({})["includeEntryExports"] is True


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
    assert production(texts)["workspaces"] == {
        "packages/*": {"entry": []},
        "apps/*": {"entry": []},
        "packages/core": {"entry": ["src/cli.ts!"]},
        "tools/*": {"entry": []},
        ".": {"entry": ["bin.ts!", "tool.ts!"]},
    }
    assert "entry" not in production(texts)


def test_production_reads_the_workspaces_of_a_manifest_s_packages() -> None:
    manifest = {"workspaces": {"packages": ["packages/*"]}}
    assert production({"package.json": json.dumps(manifest)})["workspaces"] == {
        "packages/*": {"entry": []},
        ".": {"entry": []},
    }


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
