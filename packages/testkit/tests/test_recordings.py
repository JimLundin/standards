from pathlib import Path
from typing import Final

import pytest
from checks.plan.declaration import Finished, Invocation, Tools
from checks.runtime.pins import read_pins
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from standards_testkit.catalogued import Case, Recorded
from standards_testkit.gates import AT_PINS, faked
from standards_testkit.helpers import STANDARDS, present
from standards_testkit.recorded import Output, Recording, encoded, named
from standards_testkit.recordings import (
    Gate,
    Recorder,
    Watched,
    decoded,
    gated,
    record,
    recorded,
    stale,
    statuses_of,
    watching,
)
from standards_testkit.worktrees import repository, write

VERSIONS: Final = present(read_pins(STANDARDS)).versions
CASE: Final = Case(
    rule="F401",
    unit="lint",
    files=FrozenOrderedDict({"src/a.py": "import os\n"}),
    record="unused-import",
)


def recording(version: str) -> str:
    return encoded(
        Recording(
            tools=FrozenOrderedDict({"OXLINT": version}),
            outputs=FrozenOrderedDict(),
        )
    )


def test_a_recording_gives_each_output_with_its_status(tmp_path: Path) -> None:
    write(
        tmp_path,
        files={
            "bitwise.json": (
                '{"tools": {}, "outputs":'
                ' {"oxlint.json": {"status": 1, "text": "{}"}}}'
            )
        },
    )

    assert recorded(tmp_path, name="bitwise") == {
        "oxlint.json": Recorded(output="{}", status=1)
    }
    assert recorded(tmp_path, name="missing") == {}


def test_only_a_recording_made_with_another_version_is_stale(
    tmp_path: Path,
) -> None:
    pinned = VERSIONS.get("OXLINT", "")
    write(
        tmp_path,
        files={"old.json": recording("0.1"), "new.json": recording(pinned)},
    )

    message = f"tools.env pins OXLINT={pinned}; fix: run rec"

    assert stale(tmp_path, versions=VERSIONS, command="rec") == (
        f"old.json: recorded with OXLINT=0.1, but {message}",
    )


def ruffed(invocation: Invocation) -> Finished:
    *_, path, unit = invocation.argv
    return Finished(status=1, stdout=f"{path} {unit}".encode())


def test_watching_keeps_each_run_under_the_files_its_argv_names() -> None:
    seen: Watched = []
    watched = watching(faked(ruffed), seen=seen)
    argv = FrozenList(("ruff", "--output-format=json", "/l/ruff.json", "x"))
    done = watched.run(Invocation(argv=argv, cwd="/", env=FrozenOrderedDict()))
    assert seen == [(named(argv), done)]
    assert watched.locate("ruff", environment={}) == "ruff"
    texts = {"out.json": b"/l/ruff.json x", "none.json": b""}
    assert statuses_of(seen, texts=texts) == {
        "out.json": 1,
        "ruff": 1,
        "json": 1,
        "ruff.json": 1,
        "x": 1,
    }


def test_the_gate_runs_the_unit_in_process_through_its_tools(
    tmp_path: Path,
) -> None:
    work = repository(tmp_path)
    write(work, files={"pyproject.toml": "[project]\n"})
    seen: Watched = []
    logs = gated("python")(
        work, unit="lint", tools=watching(AT_PINS, seen=seen)
    )
    assert Path(logs).is_dir()
    assert any(names == ("uv", "--version") for names, _ in seen)


def logging(tmp_path: Path, edit: str = "") -> Gate:
    def gate(project: Path, unit: str, tools: Tools) -> str:
        logs = tmp_path / "logs"
        logs.mkdir(exist_ok=True)
        argv = FrozenList(("ruff", f"{project}/src/a.py", unit))
        done = tools.run(
            Invocation(argv=argv, cwd=str(project), env=FrozenOrderedDict())
        )
        _ = (logs / "ruff.json").write_bytes(done.stdout)
        write(project, files={edit: "changed\n"} if edit else {})
        return str(logs)

    return gate


def test_recording_a_case_keeps_its_outputs_with_the_pinned_versions(
    tmp_path: Path,
) -> None:
    work = repository(tmp_path)
    prepared: list[Path] = []
    recorder = Recorder(
        laid=lambda case: {"pyproject.toml": "[project]\n", **case.files},
        folder=work,
        outputs={"ruff.json": ("RUFF",), "absent.json": ("OXLINT",)},
        prepare=prepared.append,
        tools=faked(ruffed),
    )

    names = record(
        recorder,
        cases=(CASE, Case(rule="F401", unit="lint")),
        scratch=tmp_path / "s",
        gate=logging(tmp_path),
    )

    assert names == ("unused-import",)
    assert prepared == [tmp_path / "s/unused-import/project"]
    assert decoded((work / "unused-import.json").read_text()) == Recording(
        tools=FrozenOrderedDict({"RUFF": VERSIONS.get("RUFF", "")}),
        outputs=FrozenOrderedDict({
            "ruff.json": Output(status=1, text="/project/src/a.py lint")
        }),
    )


def test_a_gate_that_changes_a_tracked_file_fails_the_recording(
    tmp_path: Path,
) -> None:
    work = repository(tmp_path)
    recorder = Recorder(
        laid=lambda case: case.files,
        folder=work,
        outputs={},
        tools=faked(ruffed),
    )

    with pytest.raises(RuntimeError, match=r"src/a\.py"):
        _ = record(
            recorder,
            cases=(CASE,),
            scratch=tmp_path / "s",
            gate=logging(tmp_path, "src/a.py"),
        )
