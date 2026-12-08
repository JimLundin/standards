lazy from pathlib import Path

import pytest
from checks.base.values import Finding, Verdict
from checks.plan.selection import Selection
from checks.runtime.markup import decode_xml
from ordered.types import FrozenList
from standards_testkit.runner import FakeGate, batch, checkout, gated, recorded
lazy from checks.plan.declaration import Context

from standards_rust.gates.rust import read_metadata
from standards_rust.rules.attribution import Evidence, passed
from tests.test_attribution import METADATA

SELECTED = ("proto", "client", "home", "app")


NEXTEST = (
    '<testsuites name="nextest-run">'
    '<testsuite name="proto"><testcase name="tests::round_trip"/></testsuite>'
    '<testsuite name="client::wire"><testcase name="tests::encodes">'
    '<failure message="no"/></testcase></testsuite>'
    '<testsuite name="home"><testcase name="tests::waits">'
    '<error message="no"/></testcase></testsuite>'
    '<testsuite name="app"><testcase name="tests::flaky">'
    '<flakyFailure message="no"/></testcase></testsuite>'
    "</testsuites>"
)


def nextest(_: Context, selected: FrozenList[str]) -> Verdict:
    credited = passed(
        "test",
        "1",
        Evidence(tests=decode_xml(NEXTEST)),
        selected,
        read_metadata(METADATA),
    )
    finding = Finding("test", "client::wire tests::encodes failed")
    return Verdict(
        "failed", "2 tests failed", "fix them", FrozenList((finding,)), credited
    )


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return checkout(tmp_path, monkeypatch)


def test_a_failed_batch_credits_the_packages_attribution_clears(
    work: Path,
) -> None:
    gate = FakeGate(
        FrozenList((batch("test", nextest),)), "rust", FrozenList(SELECTED)
    )
    found = gated(work, gate)
    assert found.statuses() == (
        ("test", "proto", "passed"),
        ("test", "client", "failed"),
        ("test", "home", "failed"),
        ("test", "app", "passed"),
    )
    proto, client, _, app = found.units
    assert not proto.findings
    assert (proto.reason, proto.fix) == (None, None)
    assert (client.reason, client.fix) == ("2 tests failed", "fix them")
    assert tuple(client.findings) == (
        Finding("test", "client::wire tests::encodes failed"),
    )
    assert recorded(work) == {
        proto.key: "rust test proto",
        app.key: "rust test app",
    }
    assert (found.status, found.run.status) == (1, "failed")
    again = gated(work, gate, Selection("commit", "verify"))
    assert again.statuses() == (
        ("test", "proto", "recorded"),
        ("test", "client", "unproven"),
        ("test", "home", "unproven"),
        ("test", "app", "recorded"),
    )
