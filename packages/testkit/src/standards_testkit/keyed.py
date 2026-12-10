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

TRUE: Final = Command(argv=FrozenList(("true",)))
NO_SUITES: Final = Suites(entries=FrozenList(), problems=FrozenList())


def versions() -> Pins:
    return {
        "UV": "0.13.8",
        "PYTHON": "3.15.2",
        "NODE": "26.13.1",
        "RUST": "nightly-2026-11-25",
        "NEXTEST": "0.9.152",
        "SCCACHE": "0.19.0",
        "DX": "0.7.10",
        "CARGO_MUTANTS": "27.1.0",
        "CARGO_MACHETE": "0.9.2",
        "SCC": "4.1.0",
        "RUFF": "0.17.6",
        "BASEDPYRIGHT": "1.40.2",
        "VULTURE": "2.16",
        "IMPORT_LINTER": "2.15",
        "AST_GREP": "0.42.1",
        "OXLINT": "1.95.0",
        "OXFMT": "0.80.0",
        "OXLINT_TSGOLINT": "7.0.2008",
        "CLOUDFLARE_OXLINT_CONFIG": "0.2.0",
        "TYPESCRIPT": "7.0.2",
        "EFFECT_TSGO": "0.73.4",
        "KNIP": "6.48.0",
        "STRYKER": "10.1.1",
        "VITEST": "5.1.1",
        "EFFECT": "4.1.5",
        "JSCPD": "5.4.3",
        "ACTIONLINT": "1.7.12",
        "SHELLCHECK": "0.11.0",
    }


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
        pins=versions(),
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
