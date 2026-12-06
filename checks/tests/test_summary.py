import io
import json
import sys
from dataclasses import asdict
lazy from pathlib import Path

from ordered.types import FrozenList
lazy import pytest

from checks.base.values import Finding
from checks.cli import main
from checks.plan.results import (
    FAILING,
    RunResult,
    RunStatus,
    Status,
    Tier,
    UnitResult,
)
from checks.plan.summary import summary


def unit(
    name: str, status: Status, seconds: float | None = None, *findings: Finding
) -> UnitResult:
    failing = status in FAILING
    return UnitResult(
        language="python",
        kind="check",
        unit=name,
        scope=".",
        key=None,
        status=status,
        reason="it broke" if failing else None,
        fix="mend it" if failing else None,
        log=f"{name}.log" if seconds is not None else None,
        seconds=seconds,
        findings=findings,
    )


def run(status: RunStatus, *errors: str, tier: Tier = "commit") -> RunResult:
    return RunResult(tier=tier, status=status, errors=errors, logs="/l")


def lines(*records: UnitResult | RunResult) -> str:
    return "".join(f"{json.dumps(asdict(record))}\n" for record in records)


def summarised(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", ["checks", "summary"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    status = main()
    captured = capsys.readouterr()
    return status, captured.out, captured.err


LINT = Finding("lint", "unused import", "a.py", 3)
DOCS = Finding("doc-links", "broken link", "README.md", 1)


def test_a_failed_run_prints_the_four_sections(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    text = lines(
        unit("lint", "failed", 2.5, LINT, LINT, DOCS),
        unit("types", "passed", 7.0),
        unit("test", "unproven"),
        unit("mutation", "skipped"),
        run("failed"),
    )
    assert summarised(monkeypatch, capsys, text) == (
        0,
        (
            "run: commit failed\n"
            "units: 1 passed, 1 failed, 1 skipped, 1 unproven\n"
            "failing:\n"
            "  failed lint (.): it broke; fix: mend it\n"
            "  unproven test (.): it broke; fix: mend it\n"
            "findings by rule:\n"
            "  2 lint\n"
            "  1 doc-links\n"
            "findings by scope:\n"
            "  3 .\n"
            "slowest:\n"
            "  7.00s types (.)\n"
            "  2.50s lint (.)\n"
        ),
        "",
    )


def test_a_clean_run_prints_only_the_counts_and_the_slowest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    timed = FrozenList(unit(f"u{n:02}", "passed", float(n)) for n in range(12))
    text = lines(*timed, unit("cached", "recorded"), run("passed"))
    status, out, err = summarised(monkeypatch, capsys, text)
    assert (status, err) == (0, "")
    assert out.splitlines() == [
        "run: commit passed",
        "units: 12 passed, 1 recorded",
        "slowest:",
        *(f"  {n}.00s u{n:02} (.)" for n in range(11, 1, -1)),
    ]


def test_the_same_records_give_the_same_text() -> None:
    entries = FrozenList((
        unit("b", "flaky", 1.0, DOCS),
        unit("a", "passed", 1.0, LINT),
        run("error", "pin missing"),
    ))
    first = summary(entries)
    assert first == summary(entries)
    assert first.lines == FrozenList((
        "run: commit error",
        "units: 1 passed, 1 flaky",
        "errors:",
        "  pin missing",
        "findings by rule:",
        "  1 doc-links",
        "  1 lint",
        "findings by scope:",
        "  2 .",
        "slowest:",
        "  1.00s a (.)",
        "  1.00s b (.)",
    ))


def test_no_records_say_so() -> None:
    assert summary(()).lines == FrozenList((
        "run: no run record",
        "units: none",
    ))


def test_a_failing_unit_without_a_reason_says_so() -> None:
    bare = UnitResult(
        language="rust",
        kind="suite",
        unit="test",
        scope="core",
        key=None,
        status="failed",
        reason=None,
        fix=None,
        log=None,
        seconds=None,
        findings=(),
    )
    assert "  failed test (core): no reason given" in summary((bare,)).lines


def test_a_line_that_is_no_record_is_refused_with_its_number(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    text = lines(unit("lint", "passed")) + '{"record":"plan"}\n'
    assert summarised(monkeypatch, capsys, text) == (
        2,
        "",
        "checks summary: line 2 is no unit or run record\n",
    )


def test_a_file_is_read_in_place_of_stdin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    recorded = tmp_path / "run.jsonl"
    _ = recorded.write_text(lines(run("passed")), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["checks", "summary", str(recorded)])
    assert main() == 0
    assert capsys.readouterr().out == "run: commit passed\nunits: none\n"


def test_each_run_is_named_in_order() -> None:
    runs = (run("passed"), run("failed", tier="release"))
    first, *_ = summary(runs).lines
    assert first == "run: commit passed, release failed"
