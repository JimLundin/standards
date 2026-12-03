import pytest
from ordered.types import FrozenList

from checks.base.schema import InvalidInputError
from checks.base.values import Finding, Outcome, required
from checks.rules.typescript.tool_output import (
    KNIP_KINDS,
    KnipRow,
    KnipSymbol,
    OxlintDiagnostic,
    compiled,
    knip_findings,
    knip_symbol,
    measure_findings,
    named,
    oxlint_finding,
    oxlint_line,
    stale_findings,
    unformatted,
)
from tests.helpers import decode_json
from tests.texts import knip, oxlint

DIAGNOSTIC = """{
    "message": "no",
    "code": "eslint(no-var)",
    "severity": "error",
    "filename": "src\\\\a.ts",
    "labels": [
        {"span": {"line": 3, "column": 5}},
        {"span": {"line": 9, "column": 1}}
    ]
}"""
BARE = '{"message": "bare", "severity": "warning", "filename": "b.ts"}'
ROW = """{
    "file": "src\\\\a.ts",
    "owners": [{"name": "team"}],
    "exports": [{"name": "x", "line": 4}, {"name": "y"}],
    "duplicates": [[{"name": "p", "line": 2}, {"name": "q"}]],
    "newKind": [{"name": "z"}],
    "cycles": [[]]
}"""


def diagnostic(text: str) -> OxlintDiagnostic:
    return decode_json(text, OxlintDiagnostic)


def symbol(text: str) -> KnipSymbol:
    return decode_json(text, KnipSymbol)


def test_unformatted_names_each_file_oxfmt_lists() -> None:
    assert unformatted((
        "src/a.ts (12ms)",
        "b c.ts (3 ms)",
        "Checking formatting...",
        "x.ts",
    )) == (
        Finding(
            "oxfmt",
            "not formatted as oxfmt formats it; fix: run oxfmt on it",
            "src/a.ts",
        ),
        Finding(
            "oxfmt",
            "not formatted as oxfmt formats it; fix: run oxfmt on it",
            "b c.ts",
        ),
    )
    assert unformatted((" a.ts (1ms)", "a.ts (ms)", "a.ts (1ms) ")) == ()


def test_compiled_reads_located_and_global_errors() -> None:
    assert compiled((
        "src/a.ts(4,7): error TS2322: Type 'x' is not assignable.",
        "error TS5083: Cannot read file.",
        "src/a.ts(4,7): warning TS1: no",
        "  continued line",
    )) == (
        Finding("TS2322", "Type 'x' is not assignable.", "src/a.ts", 4),
        Finding("TS5083", "Cannot read file.", None, None),
    )


def test_stale_findings_point_at_the_exceptions_file() -> None:
    assert stale_findings((
        "exceptions.toml (lint a.ts): matches nothing",
        "a.ts:1: other",
        "exceptions.toml lint: no",
    )) == (
        Finding(
            "stale-exception", "(lint a.ts) matches nothing", "exceptions.toml"
        ),
    )


def test_measure_findings_skip_stale_lines_and_read_optional_lines() -> None:
    assert measure_findings(
        "api",
        (
            "src/a.ts:12: exports too much",
            "src/b.ts: has no entry",
            "exceptions.toml (api src/a.ts): matches nothing",
            " src/c.ts:1: indented",
            "no location here",
        ),
    ) == (
        Finding("api", "exports too much", "src/a.ts", 12),
        Finding("api", "has no entry", "src/b.ts", None),
    )


def test_an_oxlint_diagnostic_becomes_a_finding_and_a_line() -> None:
    assert oxlint_finding(diagnostic(DIAGNOSTIC)) == Finding(
        "eslint(no-var)", "no", "src/a.ts", 3
    )
    assert oxlint_line(diagnostic(DIAGNOSTIC)) == (
        "src/a.ts:3:5: no [Error/eslint(no-var)]"
    )
    assert oxlint_finding(diagnostic(BARE)) == Finding(
        "oxlint", "bare", "b.ts", None
    )
    assert oxlint_line(diagnostic(BARE)) == "b.ts: bare [Warning/oxlint]"


def test_an_oxlint_report_keeps_its_status() -> None:
    text = f'{{"diagnostics": [{DIAGNOSTIC}, {BARE}]}}'
    assert oxlint(text, 1) == Outcome(
        FrozenList((
            "src/a.ts:3:5: no [Error/eslint(no-var)]",
            "b.ts: bare [Warning/oxlint]",
        )),
        1,
        findings=FrozenList((
            Finding("eslint(no-var)", "no", "src/a.ts", 3),
            Finding("oxlint", "bare", "b.ts", None),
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
    row = decode_json(ROW, KnipRow)
    assert knip_findings(row) == (
        Finding("knip/exports", "unused export `x`", "src/a.ts", 4),
        Finding("knip/exports", "unused export `y`", "src/a.ts", None),
        Finding("knip/duplicates", "duplicate export `p, q`", "src/a.ts", 2),
        Finding("knip/newKind", "newKind `z`", "src/a.ts", None),
    )
    assert required(KNIP_KINDS, "files") == "unused file"


def test_a_knip_report_gives_the_findings_of_every_row() -> None:
    text = """{"issues": [
        {"file": "a.ts", "files": [{"name": "a.ts"}]},
        {"file": "b.ts", "types": [{"name": "T", "line": 1}]}
    ]}"""
    assert knip(text) == (
        Finding("knip/files", "unused file `a.ts`", "a.ts", None),
        Finding("knip/types", "unused exported type `T`", "b.ts", 1),
    )
    with pytest.raises(InvalidInputError):
        _ = knip("{}")
