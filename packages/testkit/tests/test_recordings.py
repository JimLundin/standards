import os
import sys
from typing import Final, final
lazy from pathlib import Path

import pytest
from checks import cli
from checks.plan.parts import Part
from checks.plan.selection import Selection
from checks.runtime.pins import read_pins
from ordered.types import FrozenList, FrozenOrderedDict

from standards_testkit.catalogued import Case, Recorded
from standards_testkit.helpers import STANDARDS
from standards_testkit.recorded import Output, Recording, encoded
from standards_testkit.recordings import (
    Gate,
    Launcher,
    Recorder,
    decoded,
    gated,
    record,
    recorded,
    stale,
    watching,
)
from standards_testkit.worktrees import repository, write

VERSIONS: Final = read_pins(STANDARDS).versions
RUN: Final = '{"status":"passed","errors":[],"logs":"/l","record":"run"}'
CASE: Final = Case(
    "F401",
    "lint",
    FrozenOrderedDict({"src/a.py": "import os\n"}),
    record="unused-import",
)


def recording(version: str) -> str:
    return encoded(
        Recording(FrozenOrderedDict({"OXLINT": version}), FrozenOrderedDict())
    )


def test_a_recording_gives_each_output_with_its_status(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "bitwise.json": (
                '{"tools": {}, "outputs":'
                ' {"oxlint.json": {"status": 1, "text": "{}"}}}'
            )
        },
    )

    assert recorded(tmp_path, "bitwise") == {"oxlint.json": Recorded("{}", 1)}
    assert recorded(tmp_path, "missing") == {}


def test_only_a_recording_made_with_another_version_is_stale(
    tmp_path: Path,
) -> None:
    pinned = VERSIONS.get("OXLINT", "")
    write(
        tmp_path, {"old.json": recording("0.1"), "new.json": recording(pinned)}
    )

    message = f"tools.env pins OXLINT={pinned}; fix: run rec"

    assert stale(tmp_path, VERSIONS, "rec") == (
        f"old.json: recorded with OXLINT=0.1, but {message}",
    )


def test_watching_keeps_the_status_for_each_file_a_launch_names() -> None:
    statuses: dict[str, int] = {}

    def launch(argv: FrozenList[str], output: str) -> int:
        return len(argv) + len(output)

    watched = watching(launch, statuses)

    assert watched(FrozenList(("knip", "json=/l/knip.json")), "/l/out") == 8
    assert statuses == {"knip": 8, "knip.json": 8, "out": 8}


def test_the_gate_runs_in_process_and_gives_its_logs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[Part] = []

    def checked(part: Part, selection: Selection, *_given: object) -> int:
        seen.append(part)
        assert selection == Selection()
        os.chdir(tmp_path)
        _ = sys.stdout.write(f"{RUN}\n")
        return 0

    monkeypatch.setattr(cli, "checked", checked)
    here = Path.cwd()

    assert gated("python")(tmp_path, "lint") == "/l"
    assert seen == [Part("python", str(tmp_path), FrozenList(("lint",)))]
    assert Path.cwd() == here


def tool(argv: FrozenList[str], output: str) -> int:
    _ = Path(output).write_text(" ".join(argv), encoding="utf-8")
    return 1


@final
class Tools:
    @staticmethod
    def run(argv: FrozenList[str], output: str) -> int:
        return tool(argv, output)


TOOLS: Final = Tools()


def logging(tmp_path: Path, edit: str = "") -> Gate:
    def gate(project: Path, unit: str) -> str:
        logs = tmp_path / "logs"
        logs.mkdir(exist_ok=True)
        _ = TOOLS.run(
            FrozenList((f"{project}/src/a.py", unit)), f"{logs}/ruff.json"
        )
        write(project, {edit: "changed\n"} if edit else {})
        return str(logs)

    return gate


def test_recording_a_case_keeps_its_outputs_with_the_pinned_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = repository(tmp_path, monkeypatch)
    prepared: list[Path] = []
    recorder = Recorder(
        lambda case: {"pyproject.toml": "[project]\n", **case.files},
        work,
        {"ruff.json": ("RUFF",), "absent.json": ("OXLINT",)},
        (Launcher(TOOLS, "run", tool),),
        prepared.append,
    )

    names = record(
        recorder,
        (CASE, Case("F401", "lint")),
        tmp_path / "s",
        logging(tmp_path),
    )

    assert names == ("unused-import",)
    assert prepared == [tmp_path / "s/unused-import/project"]
    assert decoded((work / "unused-import.json").read_text()) == Recording(
        FrozenOrderedDict({"RUFF": VERSIONS.get("RUFF", "")}),
        FrozenOrderedDict({"ruff.json": Output(1, "/project/src/a.py lint")}),
    )


def test_a_gate_that_changes_a_tracked_file_fails_the_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = repository(tmp_path, monkeypatch)
    recorder = Recorder(lambda case: case.files, work, {}, ())

    with pytest.raises(RuntimeError, match=r"src/a\.py"):
        _ = record(
            recorder, (CASE,), tmp_path / "s", logging(tmp_path, "src/a.py")
        )
