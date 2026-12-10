from typing import Final
lazy from collections.abc import Sequence
lazy from pathlib import Path

import pytest
from checks.base.values import Finding, Verdict
from checks.plan.results import Reason
from checks.plan.selection import Selection
from checks.runtime.markup import decode_xml
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import present
from standards_testkit.runner import FakeGate, batch, checkout, gated, recorded
lazy from checks.plan.declaration import Context

from standards_rust.rules.attribution import Evidence, passed
from tests.test_attribution import METADATA
from tests.texts import read_metadata

SELECTED: Final = ("proto", "client", "home", "app")


NEXTEST: Final = (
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


def nextest(_: Context, *, selected: Sequence[str]) -> Verdict:
    credited = present(
        passed(
            "test",
            status="1",
            evidence=Evidence(tests=present(decode_xml(NEXTEST))),
            selected=selected,
            metadata=read_metadata(METADATA),
        )
    )
    finding = Finding(rule="test", message="client::wire tests::encodes failed")
    return Verdict(
        status="failed",
        reason="2 tests failed",
        fix="fix them",
        findings=FrozenList((finding,)),
        passed=credited,
    )


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return checkout(tmp_path)


def test_a_failed_batch_credits_the_packages_attribution_clears(
    work: Path,
) -> None:
    gate = FakeGate(
        declared=FrozenList((batch("test", step=nextest),)),
        language="rust",
        folders=FrozenList(SELECTED),
    )
    found = gated(work, gate=gate)
    assert found.statuses() == (
        ("test", "proto", "passed"),
        ("test", "client", "failed"),
        ("test", "home", "failed"),
        ("test", "app", "passed"),
    )
    proto, client, _, app = found.units
    assert not proto.findings
    assert proto.reason is None
    assert client.reason == Reason(text="2 tests failed", fix="fix them")
    assert FrozenList(client.findings) == (
        Finding(rule="test", message="client::wire tests::encodes failed"),
    )
    assert recorded(work) == FrozenOrderedDict({
        proto.key: "rust test proto",
        app.key: "rust test app",
    })
    assert (found.status, found.run.status) == (1, "failed")
    again = gated(work, gate=gate, selection=Selection(mode="verify"))
    assert again.missing() == ("test in client", "test in home")
