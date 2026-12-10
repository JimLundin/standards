from dataclasses import asdict, replace
from json import dumps
from typing import Final
lazy from collections.abc import Sequence

import pytest
from standards_runtime.collections import FrozenList
from standards_testkit.fakes import Spy
from standards_testkit.helpers import decode_json

from checks.base.schema import InvalidInputError
from checks.base.values import Finding
from checks.plan.results import (
    RunResult,
    Status,
    UnitResult,
    exit_code,
    run_status,
)
from checks.runtime.stream import emit

SKIPPED: Final = (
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
    return dumps(asdict(record), separators=(",", ":"))


def test_a_unit_result_is_the_json_line_of_the_decision() -> None:
    assert compact(unit("skipped")) == SKIPPED
    assert compact(decode_json(SKIPPED, schema=UnitResult)) == SKIPPED


def test_a_finding_keeps_its_place_in_the_line() -> None:
    finding = Finding(
        rule="doc-links", message="broken link", path="README.md", line=3
    )
    line = compact(
        unit("failed", finding, Finding(rule="mode", message="not executable"))
    )
    assert (
        '"findings":[{"rule":"doc-links","message":"broken link",'
        '"path":"README.md","line":3},{"rule":"mode",'
        '"message":"not executable","path":null,"line":null}]'
    ) in line
    assert FrozenList(decode_json(line, schema=UnitResult).findings) == (
        finding,
        Finding(rule="mode", message="not executable"),
    )


def test_a_field_the_record_does_not_declare_is_an_error() -> None:
    with pytest.raises(InvalidInputError):
        _ = decode_json(
            SKIPPED.replace("{", '{"extra":1,', 1), schema=UnitResult
        )


def test_the_record_field_marks_a_unit_line() -> None:
    with pytest.raises(InvalidInputError):
        _ = decode_json(
            SKIPPED.replace('"record":"unit"', '"record":"run"'),
            schema=UnitResult,
        )


def test_a_unit_that_ran_has_a_log_and_its_seconds() -> None:
    ran = replace(unit("passed"), log="/logs/lint.log", seconds=1.5)
    assert compact(decode_json(compact(ran), schema=UnitResult)) == compact(ran)
    with pytest.raises(
        ValueError, match=r"^a unit that ran has both a log and its seconds$"
    ):
        _ = replace(unit("passed"), log="/logs/lint.log")
    with pytest.raises(
        ValueError, match=r"^a unit that ran has both a log and its seconds$"
    ):
        _ = replace(unit("passed"), seconds=0.0)
    with pytest.raises(InvalidInputError):
        _ = decode_json(
            SKIPPED.replace('"seconds":null', '"seconds":1.5'),
            schema=UnitResult,
        )


def test_a_fix_stands_only_beside_a_reason() -> None:
    assert replace(unit("passed"), fix=None, reason=None).reason is None
    assert replace(unit("skipped"), fix=None).reason is not None
    with pytest.raises(
        ValueError, match=r"^a fix stands beside the reason it answers$"
    ):
        _ = replace(unit("skipped"), reason=None)
    with pytest.raises(InvalidInputError):
        _ = decode_json(
            SKIPPED.replace('"cargo-machete not installed"', "null"),
            schema=UnitResult,
        )


def test_a_run_result_closes_the_stream_as_the_decision_writes_it() -> None:
    line = '{"status":"passed","errors":[],"logs":"/logs/run","record":"run"}\n'
    written: Spy[str] = Spy()

    emit(
        written.record,
        record=RunResult(status="passed", errors=(), logs="/logs/run"),
    )
    emit(written.record, record=unit("skipped"))
    assert written.seen() == (line, f"{SKIPPED}\n")
    assert decode_json(line, schema=RunResult).record == "run"


@pytest.mark.parametrize(
    ("statuses", "errors", "status", "code"),
    FrozenList((
        ((), (), "passed", 0),
        (("passed", "flaky", "recorded", "skipped"), (), "passed", 0),
        (("passed", "failed"), (), "failed", 1),
        (("unproven", "recorded"), (), "failed", 1),
        (("passed",), ("no such check",), "error", 2),
        (("failed",), ("no such check",), "error", 2),
    )),
)
def test_the_run_fails_on_a_failed_or_unproven_unit_and_errs_on_an_error(
    statuses: Sequence[Status], errors: Sequence[str], status: str, code: int
) -> None:
    assert run_status(statuses, errors=errors) == status
    assert exit_code(run_status(statuses, errors=errors)) == code
