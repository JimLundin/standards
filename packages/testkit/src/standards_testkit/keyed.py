from typing import Final
lazy from collections.abc import Mapping

from checks.base.git_index import Entry, File, Snapshot, project
from checks.plan import units
from checks.plan.declaration import Command, Context, Unit
from checks.plan.suites import Suites
from standards_runtime.ordered import FrozenList, FrozenOrderedDict
lazy from checks.base.sides import Language
lazy from checks.plan.keys import Keys

TRUE: Final = Command(FrozenList(("true",)))
VERSIONS: Final = FrozenOrderedDict({
    "NODE": "26.13.1",
    "DX": "0.7.10",
    "RUFF": "0.17.6",
    "ACTIONLINT": "1.7.12",
    "SHELLCHECK": "0.11.0",
})
NO_SUITES: Final = Suites(FrozenList(), FrozenList())


def snapshot(
    files: Mapping[str, str], *, prefix: str = "", outside_blob: str = "f"
) -> Snapshot:
    entries = FrozenList(
        Entry(f"{prefix}{path}", "100644", f"{blob:0<40}")
        for path, blob in files.items()
    )
    outside = Entry("outside.txt", "100644", outside_blob * 40)
    worktree = entries + ((outside,) if prefix else ())
    return Snapshot("/work", prefix, "tree", entries, worktree, FrozenList())


def context(
    files: Mapping[str, str], *, prefix: str = "", outside_blob: str = "f"
) -> Context:
    return Context(
        "/work",
        "/standards",
        VERSIONS,
        snapshot(files, prefix=prefix, outside_blob=outside_blob),
        "/logs",
    )


def unit(check: str, *tools: str) -> Unit:
    return Unit(check, "project", TRUE, tools=FrozenList(tools))


def labelled(found: Keys) -> FrozenOrderedDict[str, str]:
    if found.errors:
        raise AssertionError(found.errors)
    return FrozenOrderedDict(
        (f"{check} {scope}", key) for (check, scope), key in found.keys.items()
    )


def files(given: Mapping[str, str]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}")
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
            language,
            "tree",
            "uv 0.13.8",
            FrozenOrderedDict({check: tool} if tool else {}),
            generated,
        ),
        check=check,
        scope=units.PROJECT,
        inputs=inputs,
    )
