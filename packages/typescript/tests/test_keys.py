from checks.plan import units
from checks.plan.declaration import Sources, Unit
from checks.plan.keys import keys
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import tsconfig
from standards_testkit.keyed import (
    NO_SUITES,
    TRUE,
    context,
    derived,
    files,
    labelled,
    unit,
)
from standards_testkit.planned import facts

from standards_typescript.rules.source_candidate import (
    source_candidate,
    source_candidate_inputs,
)

TSCONFIG = (
    '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
    '"module":"esnext","libReplacement":false}}'
)


TYPESCRIPT_FILES = FrozenOrderedDict({
    "app.ts": "a1",
    "app.spec.ts": "a2",
    "tsconfig.json": "a3",
})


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
