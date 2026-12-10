from json import dumps
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.results import Err, Result
from standards_testkit.helpers import entry, load, ok

from checks.base import ast_grep
from checks.base.schema import EMPTY_MAPPING, Malformed
from checks.base.values import Finding
from checks.runtime.schemas import KINDS, known

RULE: Final = "pub-field-private-struct"
MESSAGE: Final = "a `pub` field on a private struct reaches no further"
NO_FILES: Final = FrozenList[str]()


def fields(**changed: object) -> Mapping[str, object]:
    return (
        FrozenOrderedDict({
            "file": "src/a.rs",
            "range": FrozenOrderedDict({
                "start": FrozenOrderedDict({"line": 2, "column": 4})
            }),
            "ruleId": RULE,
            "severity": "error",
            "note": None,
            "message": MESSAGE,
        })
        | changed
    )


def record(**changed: object) -> str:
    return dumps(fields(**changed), default=dict)


def without(key: str) -> str:
    return dumps(
        FrozenOrderedDict({
            name: value for name, value in fields().items() if name != key
        }),
        default=dict,
    )


def parsed_result(*lines: str) -> Result[FrozenList[ast_grep.Match], Malformed]:
    report = "".join(f"{line}\n" for line in lines)
    return ast_grep.parsed(
        report, records=known(KINDS, wanted=ast_grep.wanted(report))
    )


def parsed(*lines: str) -> FrozenList[ast_grep.Match]:
    return ok(parsed_result(*lines))


def judged(
    *lines: str, files: Sequence[str] = NO_FILES, exceptions: str | None = None
) -> FrozenList[Finding]:
    report = "".join(f"{line}\n" for line in lines)
    return ok(
        ast_grep.run(
            ast_grep.Scanned(
                report=report,
                files=FrozenList(files),
                rules=FrozenOrderedSet((RULE,)),
            ),
            exceptions=load(exceptions),
            records=known(KINDS, wanted=ast_grep.wanted(report)),
        )
    ).findings


def test_a_match_prints_the_rules_note_as_its_fix() -> None:
    (match,) = parsed(record(note="drop the field's `pub`"))
    assert match.message == f"{MESSAGE}; fix: drop the field's `pub`"


def test_a_match_without_a_note_keeps_its_message() -> None:
    (match,) = parsed(without("note"))
    assert match.message == MESSAGE


def test_a_match_reads_its_place_rule_and_file_count() -> None:
    found = parsed(
        record(
            file="src\\a.rs", metadata=FrozenOrderedDict({"min_file_count": 2})
        ),
        without("metadata"),
    )
    assert found == (
        ast_grep.Match(
            path="src/a.rs",
            line=3,
            column=4,
            rule=RULE,
            message=MESSAGE,
            min_file_count=2,
        ),
        ast_grep.Match(
            path="src/a.rs",
            line=3,
            column=4,
            rule=RULE,
            message=MESSAGE,
            min_file_count=0,
        ),
    )


def at(path: str, line: int, column: int, rule: str = RULE) -> ast_grep.Match:
    return ast_grep.Match(
        path=path,
        line=line,
        column=column,
        rule=rule,
        message=MESSAGE,
        min_file_count=2,
    )


def test_a_rule_reports_once_it_reaches_its_count_in_one_file() -> None:
    found = (
        at("b.rs", 9, 0),
        at("a.rs", 5, 2),
        at("b.rs", 1, 0),
        at("a.rs", 5, 1),
        at("c.rs", 1, 0),
        at("d.rs", 1, 0),
        at("d.rs", 2, 0, "other"),
    )
    assert ast_grep.at_threshold(found) == (
        at("a.rs", 5, 1),
        at("a.rs", 5, 2),
        at("b.rs", 1, 0),
        at("b.rs", 9, 0),
    )


def test_an_exception_outside_the_scanned_files_is_left_alone() -> None:
    excepted = entry("src/*.rs", rule=RULE) + entry("src/a.rs", rule="shell")
    assert not judged(files=FrozenList(("lib/a.rs",)), exceptions=excepted)
    (stale,) = judged(
        files=FrozenList(("lib/a.rs", "src/a.rs")), exceptions=excepted
    )
    assert RULE in stale.message


def test_a_match_without_metadata_reports_at_its_first_finding() -> None:
    assert judged(record()) == (
        Finding(rule=RULE, message=MESSAGE, path="src/a.rs", line=3),
    )


def test_an_exception_covers_a_match_by_its_rule_id() -> None:
    excepted = entry("src/*.rs", rule=RULE)
    assert not judged(
        record(), files=FrozenList(("src/a.rs",)), exceptions=excepted
    )


def test_an_exception_without_a_match_is_stale() -> None:
    excepted = entry("src/*.rs", rule=RULE)
    (stale,) = judged(files=FrozenList(("src/a.rs",)), exceptions=excepted)
    assert stale.path == "exceptions.toml"


@pytest.mark.parametrize(
    ("line", "field"),
    FrozenList((
        (without("ruleId"), "ruleId"),
        (without("file"), "file"),
        (without("message"), "message"),
        (without("range"), "range"),
        (record(range=EMPTY_MAPPING), "range"),
        (
            record(metadata=FrozenOrderedDict({"min_file_count": "2"})),
            "metadata",
        ),
        ("[1]", ""),
        ("{", ""),
    )),
)
def test_a_malformed_record_reports_its_line_and_field(
    line: str, field: str
) -> None:
    location = f" in {field}" if field else ""
    message = f"ast-grep line 2: Invalid JSON for AstGrepRecord{location} "
    found = parsed_result(record(), line)
    assert isinstance(found, Err)
    assert found.error.message.startswith(message)


def test_each_rule_reads_its_case_and_the_files_its_config_shares() -> None:
    found = ast_grep.rules((
        "sgconfig.yml",
        "rules/top.yml",
        "tests/top-test.yml",
        "py/sgconfig.yaml",
        "py/rules/bare.yml",
        "py/rules/dotted.name.yml",
        "py/rules/notes.md",
        "py/rules/deep/inner.yml",
        "py/tests/dotted.name-test.yml",
        "py/tests/orphan-test.yml",
        "py/utils/shared.yml",
        "loose/rules/free.yml",
    ))
    shared = (
        "py/sgconfig.yaml",
        "py/rules/notes.md",
        "py/rules/deep/inner.yml",
        "py/tests/orphan-test.yml",
        "py/utils/shared.yml",
    )
    assert found == ast_grep.Rules(
        configs=FrozenOrderedDict({
            "rules/top.yml": "sgconfig.yml",
            "py/rules/bare.yml": "py/sgconfig.yaml",
            "py/rules/dotted.name.yml": "py/sgconfig.yaml",
        }),
        reads=FrozenOrderedDict({
            "rules/top.yml": FrozenList((
                "tests/top-test.yml",
                "sgconfig.yml",
                *shared,
                "loose/rules/free.yml",
            )),
            "py/rules/bare.yml": FrozenList(shared),
            "py/rules/dotted.name.yml": FrozenList((
                "py/tests/dotted.name-test.yml",
                *shared,
            )),
        }),
    )
