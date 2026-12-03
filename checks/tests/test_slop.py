import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.slop import request
from checks.core.slop import run as execute
from checks.core.values import Inputs, InvalidInputError, Outcome, Request
from tests.helpers import entry, ran, reads


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


SENTINEL = "sentinel-fallback-function"
GUARD = "isinstance-guard-raise"
MESSAGE = "swallows every error and returns a sentinel"


def fields(
    path: str,
    line: int,
    rule: str = SENTINEL,
    metadata: Mapping[str, object] | None = None,
    severity: str = "warning",
) -> dict[str, object]:
    return {
        "file": path,
        "range": {"start": {"line": line, "column": 4}},
        "ruleId": rule,
        "severity": severity,
        "message": MESSAGE,
        "metadata": metadata if metadata is not None else {"min_file_count": 2},
    }


def finding(
    path: str,
    line: int,
    rule: str = SENTINEL,
    metadata: Mapping[str, object] | None = None,
    severity: str = "warning",
) -> str:
    return json.dumps(fields(path, line, rule, metadata, severity))


def scanned(*findings: str, exceptions: str | None = None) -> Outcome:
    texts = FrozenOrderedDict(
        {"exceptions.toml": exceptions} if exceptions is not None else {}
    )
    return run((), Inputs(texts, "".join(f"{f}\n" for f in findings)))


def test_request_reads_the_exceptions_and_the_findings_on_stdin() -> None:
    assert reads(request((), Inputs())) == Request(
        FrozenList(("exceptions.toml",)), stdin=True
    )


def test_a_rule_below_its_file_count_passes() -> None:
    outcome = scanned(finding("src/a.py", 2))
    assert outcome.lines == ("All checks passed",)
    assert outcome.status == 0


def test_a_rule_at_its_file_count_reports_each_finding() -> None:
    outcome = scanned(finding("src/a.py", 2), finding("src/a.py", 9))
    assert outcome.lines == (
        f"src/a.py:3:5: {SENTINEL} {MESSAGE}",
        f"src/a.py:10:5: {SENTINEL} {MESSAGE}",
        "Found 2 issues",
    )
    assert outcome.status == 1


def test_the_file_count_is_per_file_and_per_rule() -> None:
    outcome = scanned(
        finding("src/a.py", 2),
        finding("src/b.py", 2),
        finding("src/b.py", 5, "except-return-static-sentinel"),
    )
    assert outcome.lines == ("All checks passed",)


def test_a_rule_gates_whatever_its_severity() -> None:
    outcome = scanned(
        finding("src/a.py", 2, GUARD, severity="info"),
        finding("src/a.py", 9, GUARD, severity="info"),
    )
    assert outcome.lines == (
        f"src/a.py:3:5: {GUARD} {MESSAGE}",
        f"src/a.py:10:5: {GUARD} {MESSAGE}",
        "Found 2 issues",
    )
    assert outcome.status == 1


def test_a_rule_without_a_file_count_reports_its_first_finding() -> None:
    outcome = scanned(finding("src/a.py", 0, "for-range-len", {}))
    assert outcome.lines == (
        f"src/a.py:1:5: for-range-len {MESSAGE}",
        "Found 1 issues",
    )


def test_a_rule_with_metadata_but_no_file_count_reports_its_first_finding() -> (
    None
):
    outcome = scanned(
        finding("src/a.py", 0, "for-range-len", {"category": "slop"})
    )
    assert outcome.lines == (
        f"src/a.py:1:5: for-range-len {MESSAGE}",
        "Found 1 issues",
    )


def without(key: str) -> str:
    record = fields("src/a.py", 2)
    return json.dumps({
        name: value for name, value in record.items() if name != key
    })


@pytest.mark.parametrize(
    ("line", "field"),
    [
        (without("ruleId"), "ruleId"),
        (without("file"), "file"),
        (without("message"), "message"),
        (without("range"), "range"),
        (json.dumps({**fields("src/a.py", 2), "range": {}}), "range"),
        (without("metadata"), "metadata"),
        (finding("src/a.py", 2, metadata={"min_file_count": "2"}), "metadata"),
        ("[1]", ""),
        ("{", ""),
    ],
)
def test_a_malformed_record_reports_its_line_and_field(
    line: str, field: str
) -> None:
    location = f" in {field}" if field else ""
    message = f"^ast-grep line 2: Invalid JSON for AstGrepRecord{location} "
    with pytest.raises(InvalidInputError, match=message):
        _ = scanned(finding("src/a.py", 0), line)


def test_an_exception_drops_the_findings_of_its_rule_in_its_paths() -> None:
    outcome = scanned(
        finding("src/a.py", 2),
        finding("src/a.py", 9),
        exceptions=entry("src/*.py", f"slop:{SENTINEL}"),
    )
    assert outcome.lines == ("All checks passed",)


def test_an_exception_of_another_rule_drops_nothing() -> None:
    outcome = scanned(
        finding("src/a.py", 2),
        finding("src/a.py", 9),
        exceptions=entry("src/*.py", "slop:for-range-len"),
    )
    *_, summary = outcome.lines
    assert summary == "Found 2 issues"


def test_a_slop_exception_needs_a_finding_at_the_file_threshold() -> None:
    path = "src/a.py"
    rule = f"slop:{SENTINEL}"
    texts = FrozenOrderedDict({
        "exceptions.toml": entry("src/*.py", rule) + entry(path, rule)
    })
    one = f"{finding(path, 2)}\n"
    live = run((path,), Inputs(texts, f"{one}{finding(path, 9)}\n"))
    assert live.status == 0
    stale = run((path,), Inputs(texts, one))
    assert stale.status == 1
    assert tuple(
        label
        for label, _, _ in (line.partition(": ") for line in stale.lines[:-1])
    ) == (
        f"exceptions.toml (src/*.py, {rule})",
        f"exceptions.toml ({path}, {rule})",
    )
    assert run(("other.py",), Inputs(texts)).status == 0
