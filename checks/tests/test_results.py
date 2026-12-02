import json
from dataclasses import asdict, replace

import pytest

from checks.base.decoding import DecodeError, decode_json
from checks.plan.results import Finding, Status, UnitResult

SKIPPED = (
    '{"language":"rust","kind":"check","unit":"unused-dependencies",'
    '"scope":".","key":"3f9c","status":"skipped",'
    '"reason":"cargo-machete not installed","fix":"install cargo-machete",'
    '"log":null,"seconds":null,"findings":[],"record":"unit"}'
)


def unit(status: Status, *findings: Finding) -> UnitResult:
    return UnitResult(
        language="rust",
        kind="check",
        unit="unused-dependencies",
        scope=".",
        key="3f9c",
        status=status,
        reason="cargo-machete not installed",
        fix="install cargo-machete",
        log=None,
        seconds=None,
        findings=findings,
    )


def compact(record: UnitResult) -> str:
    return json.dumps(asdict(record), separators=(",", ":"))


def test_a_unit_result_is_the_json_line_of_the_decision() -> None:
    assert compact(unit("skipped")) == SKIPPED
    assert compact(decode_json(SKIPPED, UnitResult)) == SKIPPED


def test_a_finding_keeps_its_place_in_the_line() -> None:
    finding = Finding("doc-links", "broken link", "README.md", 3)
    line = compact(unit("failed", finding, Finding("mode", "not executable")))
    assert (
        '"findings":[{"rule":"doc-links","message":"broken link",'
        '"path":"README.md","line":3},{"rule":"mode",'
        '"message":"not executable","path":null,"line":null}]'
    ) in line
    assert tuple(decode_json(line, UnitResult).findings) == (
        finding,
        Finding("mode", "not executable"),
    )


def test_a_field_the_record_does_not_declare_is_an_error() -> None:
    with pytest.raises(DecodeError):
        _ = decode_json(SKIPPED.replace("{", '{"extra":1,', 1), UnitResult)


def test_the_record_field_marks_a_unit_line() -> None:
    with pytest.raises(DecodeError):
        _ = decode_json(
            SKIPPED.replace('"record":"unit"', '"record":"run"'), UnitResult
        )


def test_a_unit_that_ran_has_a_log_and_its_seconds() -> None:
    ran = replace(unit("passed"), log="/logs/lint.log", seconds=1.5)
    assert compact(decode_json(compact(ran), UnitResult)) == compact(ran)
    with pytest.raises(ValueError, match="both a log and its seconds"):
        _ = replace(unit("passed"), log="/logs/lint.log")
    with pytest.raises(ValueError, match="both a log and its seconds"):
        _ = replace(unit("passed"), seconds=0.0)
    with pytest.raises(DecodeError):
        _ = decode_json(
            SKIPPED.replace('"seconds":null', '"seconds":1.5'), UnitResult
        )


def test_a_fix_stands_only_beside_a_reason() -> None:
    assert replace(unit("passed"), fix=None, reason=None).reason is None
    assert replace(unit("skipped"), fix=None).reason is not None
    with pytest.raises(ValueError, match="beside the reason"):
        _ = replace(unit("skipped"), reason=None)
    with pytest.raises(DecodeError):
        _ = decode_json(
            SKIPPED.replace('"cargo-machete not installed"', "null"), UnitResult
        )
