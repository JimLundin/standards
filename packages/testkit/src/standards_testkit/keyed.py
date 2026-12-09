from typing import Final
lazy from collections.abc import Mapping

from checks.base.git_index import Entry, File, Snapshot, project
from checks.plan import units
from checks.plan.declaration import Command, Context, Unit
from checks.plan.suites import Suites
from standards_runtime.collections import FrozenList, FrozenOrderedDict
lazy from checks.base.pins import PinName, Pins
lazy from checks.base.sides import Language
lazy from checks.plan.keys import Keys

from standards_testkit.helpers import PINS

VERSIONS: Final[Pins] = {
    **PINS,
    "NODE": "26.13.1",
    "DX": "0.7.10",
    "RUFF": "0.17.6",
    "ACTIONLINT": "1.7.12",
    "SHELLCHECK": "0.11.0",
}

TRUE: Final = Command(argv=FrozenList(("true",)))
NO_SUITES: Final = Suites(entries=FrozenList(), problems=FrozenList())


def snapshot(
    files: Mapping[str, str], *, prefix: str = "", outside_blob: str = "f"
) -> Snapshot:
    entries = FrozenList(
        Entry(path=f"{prefix}{path}", mode="100644", blob=f"{blob:0<40}")
        for path, blob in files.items()
    )
    outside = Entry(path="outside.txt", mode="100644", blob=outside_blob * 40)
    worktree = entries + ((outside,) if prefix else ())
    return Snapshot(
        root="/work",
        prefix=prefix,
        tree="tree",
        index=entries,
        worktree=worktree,
        ignored=FrozenList(),
    )


def context(
    files: Mapping[str, str], *, prefix: str = "", outside_blob: str = "f"
) -> Context:
    return Context(
        project="/work",
        standards="/standards",
        pins=VERSIONS,
        snapshot=snapshot(files, prefix=prefix, outside_blob=outside_blob),
        logs="/logs",
    )


def unit(check: str, *tools: PinName) -> Unit:
    return Unit(check=check, scope="project", run=TRUE, tools=FrozenList(tools))


def labelled(found: Keys) -> FrozenOrderedDict[str, str]:
    if found.errors:
        raise AssertionError(found.errors)
    return FrozenOrderedDict(
        (f"{check} {scope}", key) for (check, scope), key in found.keys.items()
    )


def files(given: Mapping[str, str]) -> FrozenList[File]:
    return FrozenList(
        File(path=entry.path, blob=f"{entry.mode} {entry.blob}")
        for entry in project(snapshot(given))
    )


def derived(
    language: Language,
    *,
    check: str,
    inputs: str,
    tool: str = "",
    generated: str = "",
) -> str:
    return units.key(
        units.Context(
            language=language,
            standards="tree",
            toolchain="uv 0.13.8",
            tools=FrozenOrderedDict({check: tool} if tool else {}),
            input_key=generated,
        ),
        check=check,
        scope=units.PROJECT,
        inputs=inputs,
    )
