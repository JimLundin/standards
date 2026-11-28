import json
lazy from collections.abc import Mapping

from ordered import FrozenList

from checks.core.tools import request, run
from checks.core.values import Inputs, Request, parse_json
from tests.helpers import entry, inputs

WRITTEN = "node_modules/.cache/standards/knip.json"
TESTS = (
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
    "**/*.test.*",
    "**/*.spec.*",
)


def production(texts: Mapping[str, str]) -> Mapping[str, object]:
    outcome = run(("knip-config",), inputs(texts))
    assert outcome.lines == (WRITTEN,)
    return parse_json(outcome.writes[WRITTEN])


def test_knip_config_reads_the_project_s_knip_config_and_exceptions() -> None:
    assert request(("knip-config",), Inputs()) == Request(
        FrozenList(("knip.json", "knip.jsonc", "exceptions.toml"))
    )


def test_the_test_files_leave_production_as_ignored_files() -> None:
    assert production({}) == {"ignore": [], "ignoreFiles": [*TESTS]}


def test_the_project_s_config_stays_with_the_test_files_after_its_own() -> None:
    config = {
        "$schema": "s",
        "ignoreFiles": ["scripts/**"],
        "workspaces": {"packages/core": {"entry": ["src/cli.ts!"]}},
    }
    assert production({"knip.jsonc": json.dumps(config)}) == {
        **config,
        "ignore": [],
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
        "ignoreFiles": [*TESTS],
    }
