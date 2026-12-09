from typing import Final

import pytest
from checks.base.schema import InvalidInputError
from checks.base.values import Finding, Outcome, required
from standards_runtime.collections import FrozenList
from standards_testkit.helpers import decode_json

from standards_typescript.rules.tool_output import (
    KNIP_KINDS,
    KnipRow,
    KnipSymbol,
    OxlintDiagnostic,
    compiled,
    knip_findings,
    knip_symbol,
    named,
    oxlint_finding,
    oxlint_line,
    unformatted,
)
from tests.texts import knip, oxlint

DIAGNOSTIC: Final = """{
    "message": "no",
    "code": "eslint(no-var)",
    "severity": "error",
    "filename": "src\\\\a.ts",
    "labels": [
        {"span": {"line": 3, "column": 5}},
        {"span": {"line": 9, "column": 1}}
    ]
}"""
BARE: Final = '{"message": "bare", "severity": "warning", "filename": "b.ts"}'
ROW: Final = """{
    "file": "src\\\\a.ts",
    "owners": [{"name": "team"}],
    "exports": [{"name": "x", "line": 4}, {"name": "y"}],
    "duplicates": [[{"name": "p", "line": 2}, {"name": "q"}]],
    "newKind": [{"name": "z"}],
    "cycles": [[]]
}"""


def diagnostic(text: str) -> OxlintDiagnostic:
    return decode_json(text, schema=OxlintDiagnostic)


def symbol(text: str) -> KnipSymbol:
    return decode_json(text, schema=KnipSymbol)


def test_unformatted_names_each_path_oxfmt_lists() -> None:
    assert unformatted(("src/a.ts", "b c.ts", "", "src\\d.ts")) == FrozenList(
        Finding(
            rule="oxfmt",
            message="not formatted as oxfmt formats it; fix: run oxfmt on it",
            path=path,
        )
        for path in ("src/a.ts", "b c.ts", "src/d.ts")
    )


def test_compiled_reads_located_and_global_errors() -> None:
    assert compiled((
        "src/a.ts(4,7): error TS2322: Type 'x' is not assignable.",
        "error TS5083: Cannot read file.",
        "src/a.ts(4,7): warning TS1: no",
        "  continued line",
    )) == (
        Finding(
            rule="TS2322",
            message="Type 'x' is not assignable.",
            path="src/a.ts",
            line=4,
        ),
        Finding(
            rule="TS5083", message="Cannot read file.", path=None, line=None
        ),
    )


def test_an_oxlint_diagnostic_becomes_a_finding_and_a_line() -> None:
    assert oxlint_finding(diagnostic(DIAGNOSTIC)) == Finding(
        rule="eslint(no-var)", message="no", path="src/a.ts", line=3
    )
    assert oxlint_line(diagnostic(DIAGNOSTIC)) == (
        "src/a.ts:3:5: no [Error/eslint(no-var)]"
    )
    assert oxlint_finding(diagnostic(BARE)) == Finding(
        rule="oxlint", message="bare", path="b.ts", line=None
    )
    assert oxlint_line(diagnostic(BARE)) == "b.ts: bare [Warning/oxlint]"


def test_an_oxlint_report_keeps_its_status() -> None:
    text = f'{{"diagnostics": [{DIAGNOSTIC}, {BARE}]}}'
    assert oxlint(text, 1) == Outcome(
        lines=FrozenList((
            "src/a.ts:3:5: no [Error/eslint(no-var)]",
            "b.ts: bare [Warning/oxlint]",
        )),
        status=1,
        findings=FrozenList((
            Finding(
                rule="eslint(no-var)", message="no", path="src/a.ts", line=3
            ),
            Finding(rule="oxlint", message="bare", path="b.ts", line=None),
        )),
    )
    assert oxlint('{"diagnostics": []}', 0) == Outcome()
    with pytest.raises(InvalidInputError):
        _ = oxlint("not json", 0)


def test_knip_symbols_are_named_with_their_namespace() -> None:
    first = symbol('{"name": "a"}')
    second = symbol('{"name": "b", "line": 2}')
    assert named(first) == "a"
    assert named(symbol('{"name": "a", "namespace": "ns"}')) == "ns.a"
    assert named(symbol('{"name": "a", "namespace": ""}')) == "a"
    assert knip_symbol(first) == (first,)
    assert knip_symbol((first, second)) == (first, second)


def test_knip_findings_name_each_kind_of_a_row() -> None:
    row = decode_json(ROW, schema=KnipRow)
    assert knip_findings(row) == (
        Finding(
            rule="knip/exports",
            message="unused export `x`",
            path="src/a.ts",
            line=4,
        ),
        Finding(
            rule="knip/exports",
            message="unused export `y`",
            path="src/a.ts",
            line=None,
        ),
        Finding(
            rule="knip/duplicates",
            message="duplicate export `p, q`",
            path="src/a.ts",
            line=2,
        ),
        Finding(
            rule="knip/newKind",
            message="newKind `z`",
            path="src/a.ts",
            line=None,
        ),
    )
    assert required(KNIP_KINDS, key="files") == "unused file"


def test_a_knip_report_gives_the_findings_of_every_row() -> None:
    text = """{"issues": [
        {"file": "a.ts", "files": [{"name": "a.ts"}]},
        {"file": "b.ts", "types": [{"name": "T", "line": 1}]}
    ]}"""
    assert knip(text) == (
        Finding(
            rule="knip/files",
            message="unused file `a.ts`",
            path="a.ts",
            line=None,
        ),
        Finding(
            rule="knip/types",
            message="unused exported type `T`",
            path="b.ts",
            line=1,
        ),
    )
    with pytest.raises(InvalidInputError):
        _ = knip("{}")
