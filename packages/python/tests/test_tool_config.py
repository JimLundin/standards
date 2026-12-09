from json import dumps
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import InvalidInputError, JsonValue, Malformed
from checks.base.values import Outcome, matches, required
from ordered.types import FrozenList
from standards_testkit.helpers import (
    decode_json,
    decode_toml,
    entry,
    excepted,
    load,
)

from standards_python.rules import tool_config as python_tool_config
from standards_python.rules.pyproject import Ruff
from standards_python.rules.tool_config import ruff_config, ruff_stale
from tests.texts import basedpyright_config, ruff_run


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


def ruff_ignores(
    texts: Mapping[str, str], shell: Sequence[str] = ()
) -> Mapping[str, FrozenList[str]]:
    line = ruff_config(excepted(texts).entries, shell)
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
        + entry("a.py", "for-range-len")
        + entry("a.py", "STR001")
    }
    ignores = ruff_ignores(texts)
    assert required(ignores, "a.py") == ("E501", "T201")
    assert required(ignores, "b.py") == ("F401",)


def test_ruff_config_lets_the_shell_take_effects() -> None:
    ignores = ruff_ignores({}, ("src/app/shell.py",))
    assert required(ignores, "src/app/shell.py") == ("TID251", "S404", "S603")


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


def test_basedpyright_names_the_standard_it_cannot_read() -> None:
    with pytest.raises(InvalidInputError, match=r"^std\.toml: "):
        _ = python_tool_config.basedpyright_config(
            "std.toml", Malformed("bad"), ()
        )
    with pytest.raises(
        KeyError, match=r"std\.toml: missing tool\.basedpyright"
    ):
        _ = basedpyright_config("std.toml", "", ())


def test_ruff_skips_entries_over_a_file_it_could_not_parse() -> None:
    texts = {
        "exceptions.toml": entry("src/**", "E501") + entry("src/a.py", "ALL")
    }
    found = dumps([
        {"code": "F401", "name": "unused-import", "filename": "/work/src/a.py"},
        {"code": "invalid-syntax", "name": None, "filename": "/work/src/b.py"},
    ])
    ran = ruff_run("/work/src/a.py\n/work/src/b.py\n", found, "/work")
    outcome = ruff_stale(ran, ("src/a.py", "src/b.py"), excepted(texts))
    assert outcome == Outcome()
