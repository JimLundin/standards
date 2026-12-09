from typing import Final
lazy from collections.abc import Iterator

import pytest
from checks.base.exceptions import Issue
from checks.base.schema import JSON_TABLE, Wanted
from checks.runtime.schemas import KINDS
lazy from checks.rules.repository.drift import Snapshot

from standards_testkit.drift import Drift, issues, refused
from standards_testkit.snapshots import Snapshots

FIRST: Final = '{"a": 1}'
SECOND: Final = '{"b": 2}'


def wanted(snapshot: Snapshot) -> Iterator[Wanted]:
    yield Wanted(JSON_TABLE, snapshot.project.get("a.json", ""))
    if snapshot.records:
        yield Wanted(JSON_TABLE, SECOND)


def test_a_drifted_snapshot_holds_its_files_and_their_staged_records() -> None:
    found = Snapshots(KINDS, wanted)({"a.json": FIRST}, {"std.toml": "x"})
    assert found.files == ("a.json",)
    assert found.project == {"a.json": FIRST}
    assert found.standards == {"std.toml": "x"}
    assert found.resolved == {}
    assert found.records == {
        Wanted(JSON_TABLE, FIRST): {"a": 1},
        Wanted(JSON_TABLE, SECOND): {"b": 2},
    }


def test_a_drifted_snapshot_may_list_more_files_and_resolve_some() -> None:
    snapshot = Snapshots(KINDS, wanted)
    found = snapshot({"a.json": FIRST}, {}, ("a.json", "b.txt"), {"b": "c"})
    assert found.files == ("a.json", "b.txt")
    assert found.resolved == {"b": "c"}


def test_a_drift_issue_names_its_key_and_the_exception_it_allows() -> None:
    assert issues(Drift("a.toml", "tool.x", "x is off; fix: turn it on")) == (
        Issue(
            "a.toml",
            (
                "x is off; fix: turn it on, or, if it can't apply, a"
                " `drift:tool.x` exception with its reason"
            ),
            "drift:tool.x",
        ),
    )


def test_a_refusal_is_the_issue_it_names() -> None:
    assert refused(("a.py", "no; fix: yes")) == (Issue("a.py", "no; fix: yes"),)


def test_drift_issues_must_name_the_fix() -> None:
    with pytest.raises(AssertionError):
        _ = issues(Drift("a.toml", "tool.x", "x is off"))
    with pytest.raises(AssertionError):
        _ = refused(("a.py", "no"))
