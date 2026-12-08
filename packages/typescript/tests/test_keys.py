lazy from collections.abc import Mapping

from checks.base.git_index import Entry, File, Snapshot, project
from checks.plan import units
from checks.plan.declaration import Command, Context, Sources, Unit
from checks.plan.keys import Facts, Keys, keys
from checks.plan.suites import Suites
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import exception_document, tsconfig
lazy from checks.base.sides import Language

from standards_typescript.rules.source_candidate import (
    source_candidate,
    source_candidate_inputs,
)

TRUE = Command(FrozenList(("true",)))


VERSIONS = FrozenOrderedDict({
    "NODE": "26.13.1",
    "DX": "0.7.10",
    "RUFF": "0.17.6",
    "ACTIONLINT": "1.7.12",
    "SHELLCHECK": "0.11.0",
})


TSCONFIG = (
    '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
    '"module":"esnext","libReplacement":false}}'
)


TYPESCRIPT_FILES = FrozenOrderedDict({
    "app.ts": "a1",
    "app.spec.ts": "a2",
    "tsconfig.json": "a3",
})


NO_SUITES = Suites(FrozenList(), FrozenList())


def snapshot(files: Mapping[str, str], prefix: str = "") -> Snapshot:
    entries = FrozenList(
        Entry(f"{prefix}{path}", "100644", f"{blob:0<40}")
        for path, blob in files.items()
    )
    outside = Entry("outside.txt", "100644", "f" * 40)
    worktree = entries + ((outside,) if prefix else ())
    return Snapshot("/work", prefix, "tree", entries, worktree, FrozenList())


def context(files: Mapping[str, str], prefix: str = "") -> Context:
    return Context(
        "/work", "/standards", VERSIONS, snapshot(files, prefix), "/logs"
    )


def facts(language: Language = "python", **given: str) -> Facts:
    return Facts(
        language=language,
        tier="commit",
        standards="tree",
        toolchain="uv 0.13.8",
        generated=given.get("generated", ""),
        packages=FrozenOrderedDict(),
        exceptions=exception_document(given.get("exceptions")),
    )


def unit(check: str, *tools: str) -> Unit:
    return Unit(check, "commit", "project", TRUE, tools=FrozenList(tools))


def labelled(found: Keys) -> FrozenOrderedDict[str, str]:
    assert not found.errors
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
        check,
        units.PROJECT,
        inputs,
    )


def candidate(config: str | None) -> Sources:
    found = source_candidate(
        files(TYPESCRIPT_FILES),
        tsconfig(config) if config is not None else None,
    )
    return Sources("linux sensitive", bool, bool, lambda _: found)


def test_a_sources_unit_gets_the_second_key_of_the_units_command() -> None:
    api = Unit(
        "api",
        "commit",
        "project",
        TRUE,
        tools=FrozenList(("NODE",)),
        sources=candidate(TSCONFIG),
    )
    found = labelled(
        keys(
            facts("typescript", generated="generated"),
            context(TYPESCRIPT_FILES),
            (api, unit("lint")),
            NO_SUITES,
        )
    )
    listed = files(TYPESCRIPT_FILES)
    sources = units.digest(("linux sensitive", source_candidate_inputs(listed)))
    whole = units.fingerprint(listed)
    assert found == {
        "api .": derived("typescript", "api", whole, "26.13.1", "generated"),
        "api @sources": units.key(
            units.Context(
                "typescript",
                "tree",
                "uv 0.13.8",
                FrozenOrderedDict({"api": "26.13.1"}),
                "generated",
            ),
            "api",
            units.SOURCE_CANDIDATE,
            sources,
        ),
        "lint .": derived("typescript", "lint", whole, "", "generated"),
    }


def test_a_project_without_a_closed_config_has_no_sources_key() -> None:
    api = Unit("api", "commit", "project", TRUE, sources=candidate(""))
    found = keys(
        facts("typescript"), context(TYPESCRIPT_FILES), (api,), NO_SUITES
    )
    assert tuple(labelled(found)) == ("api .",)


def test_a_project_without_a_config_is_keyed_as_an_empty_config() -> None:
    absent = Unit("api", "commit", "project", TRUE, sources=candidate(None))
    empty = Unit("api", "commit", "project", TRUE, sources=candidate(""))
    found = keys(
        facts("typescript"), context(TYPESCRIPT_FILES), (absent,), NO_SUITES
    )
    assert found == keys(
        facts("typescript"), context(TYPESCRIPT_FILES), (empty,), NO_SUITES
    )
    assert tuple(labelled(found)) == ("api .",)
