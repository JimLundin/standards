import json
from typing import Final
lazy from collections.abc import Mapping

from checks.base.values import required
from ordered.types import FrozenList
from standards_testkit.helpers import entry, excepted
lazy from checks.base.values import Outcome

from tests.texts import typescript_api_run

RECORDS: Final = "measure.jsonl"
ONLY_DATA: Final = "; the core's API takes only data"


def reached(path: str, line: int, name: str, api: str) -> str:
    return json.dumps({
        "api": api,
        "export": name,
        "layer": "core",
        "line": line,
        "path": path,
        "root": "packages/core",
    })


def counted(path: str) -> str:
    return json.dumps({
        "decisions": 1,
        "function": "f",
        "layer": "core",
        "line": 1,
        "path": path,
        "root": "packages/core",
    })


def unread(path: str, layer: str) -> str:
    return json.dumps({
        "error": "not in the project",
        "layer": layer,
        "path": path,
        "root": "packages/core",
    })


def run(texts: Mapping[str, str]) -> Outcome:
    return typescript_api_run(required(texts, RECORDS), excepted(texts))


def test_each_thing_a_core_export_reaches_that_isnt_data_is_a_finding() -> None:
    records = "\n".join((
        reached("packages/core/src/b.ts", 3, "promised", "reaches `Promise`"),
        counted("packages/core/src/b.ts"),
        reached(
            "packages/core/src/a.ts",
            2,
            "Runner",
            "is a class with methods, `run`",
        ),
    ))
    outcome = run({RECORDS: records})
    assert outcome.lines == FrozenList((
        f"packages/core/src/a.ts:2: `Runner` is a class with methods, `run`{ONLY_DATA}",
        f"packages/core/src/b.ts:3: `promised` reaches `Promise`{ONLY_DATA}",
        "Found 2 issues",
    ))
    assert outcome.status == 1


def test_an_api_exception_clears_its_files_findings() -> None:
    records = "\n".join((
        reached("packages/core/src/a.ts", 2, "f", "reaches `Promise`"),
        reached("packages/core/src/b.ts", 2, "g", "reaches `Promise`"),
    ))
    texts = {
        RECORDS: records,
        "exceptions.toml": entry("packages/core/src/a.ts", "api"),
    }
    assert run(texts).lines == FrozenList((
        f"packages/core/src/b.ts:2: `g` reaches `Promise`{ONLY_DATA}",
        "Found 1 issues",
    ))


def test_a_core_file_that_cant_be_read_fails_and_another_layers_doesnt() -> (
    None
):
    records = "\n".join((
        unread("packages/core/src/gone.ts", "core"),
        unread("packages/shell/src/gone.ts", "shell"),
    ))
    assert run({RECORDS: records}).lines == FrozenList((
        "packages/core/src/gone.ts: cannot be judged: not in the project",
        "Found 1 issues",
    ))


def test_a_files_findings_list_its_unread_failure_then_its_lines_in_order() -> (
    None
):
    path = "packages/core/src/a.ts"
    records = "\n".join((
        reached(path, 3, "late", "reaches `Promise`"),
        reached(path, 1, "early", "reaches `Promise`"),
        unread(path, "core"),
    ))
    assert run({RECORDS: records}).lines == FrozenList((
        f"{path}: cannot be judged: not in the project",
        f"{path}:1: `early` reaches `Promise`{ONLY_DATA}",
        f"{path}:3: `late` reaches `Promise`{ONLY_DATA}",
        "Found 3 issues",
    ))


def test_an_api_glob_stays_live_until_its_last_finding_is_removed() -> None:
    glob = "packages/core/src/*.ts"
    path = "packages/core/src/a.ts"
    exceptions = entry(glob, "api") + entry(path, "api")
    live = {
        RECORDS: reached(path, 3, "f", "reaches `Promise`"),
        "exceptions.toml": exceptions,
    }
    assert run(live).status == 0
    stale = run({**live, RECORDS: counted(path)})
    assert stale.status == 1
    assert any(glob in line for line in stale.lines)
    assert any(path in line for line in stale.lines)
    assert run({RECORDS: counted(path)}).status == 0


def test_an_unmeasured_file_cannot_prove_an_api_exception_stale() -> None:
    path = "packages/core/src/a.ts"
    texts = {
        RECORDS: unread(path, "core"),
        "exceptions.toml": entry(path, "api"),
    }
    assert run(texts).lines == ("All checks passed",)


def test_an_unread_core_file_is_an_api_finding() -> None:
    records = unread("packages/core/src/gone.ts", "core")
    found = run({RECORDS: records}).findings
    assert tuple(finding.rule for finding in found) == ("api",)


def test_an_api_run_leaves_other_rules_exceptions_alone() -> None:
    path = "packages/core/src/a.ts"
    texts = {RECORDS: counted(path), "exceptions.toml": entry(path, "mode")}
    assert run(texts).lines == ("All checks passed",)
