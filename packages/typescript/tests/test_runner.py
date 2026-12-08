lazy from pathlib import Path

import pytest
from checks.plan.declaration import Sources, Unit
from ordered.types import FrozenList
from standards_testkit.fakes import PASS
from standards_testkit.runner import (
    FakeGate,
    calls,
    checkout,
    gated,
    recorded,
    write,
)
lazy from checks.plan.declaration import Context

from standards_typescript.gates.typescript import candidate_inputs
from tests.test_keys import TSCONFIG


def sourced(*, proven: bool) -> FakeGate:
    def answer(_: Context) -> bool:
        return proven

    api = Unit(
        "api",
        "commit",
        "project",
        PASS,
        sources=Sources("linux", bool, answer, candidate_inputs),
    )
    return FakeGate(FrozenList((api,)), "typescript")


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return checkout(tmp_path, monkeypatch)


def test_a_pass_is_also_recorded_under_the_sources_key_when_proven(
    work: Path,
) -> None:
    write(work / "project/tsconfig.json", TSCONFIG)
    write(work / "project/app.ts", "export const value = 1;\n")
    (work / "project/app.py").unlink()
    for folder in ("a", "b"):
        (work / "project" / folder / "lib.py").unlink()
    (unproven,) = gated(work, sourced(proven=False)).units
    assert recorded(work) == {unproven.key: "typescript api ."}
    write(work / "project/app.spec.ts", "test();\n")
    (result,) = gated(work, sourced(proven=True)).units
    assert result.key != unproven.key
    assert FrozenList(sorted(recorded(work).values())) == (
        "typescript api .",
        "typescript api .",
        "typescript api @sources",
    )
    write(work / "project/app.spec.ts", "test(); test();\n")
    again = gated(work, sourced(proven=True))
    assert again.statuses() == (("api", ".", "recorded"),)
    assert not calls(work)[2:]
