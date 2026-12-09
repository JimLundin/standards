from typing import Final
lazy from collections.abc import Mapping

import pytest
from checks.base.git_index import File
from checks.base.schema import JsonValue, Malformed
from checks.plan import units
from ordered.types import FrozenList, FrozenOrderedDict

from standards_typescript.rules.source_candidate import (
    closed_resolution,
    source_candidate_inputs,
    standalone,
    standalone_config,
)

CLOSED: Final[Mapping[str, JsonValue]] = FrozenOrderedDict({
    "noResolve": True,
    "types": [],
    "module": "esnext",
    "libReplacement": False,
    "strict": True,
})
CONFIG: Final[Mapping[str, JsonValue]] = FrozenOrderedDict({
    "compilerOptions": {**CLOSED},
    "files": ["src/a.ts", "src/b.ts"],
})
LISTING: Final = FrozenList((
    File("tsconfig.json", "100644 a"),
    File("src/a.ts", "100644 b"),
    File("src/b.ts", "100755 c"),
))


def test_a_closed_compiler_resolves_nothing_outside_its_files() -> None:
    assert closed_resolution({**CLOSED})


@pytest.mark.parametrize(
    "compiler",
    [
        None,
        ["noResolve"],
        {**CLOSED, "noResolve": False},
        {key: value for key, value in CLOSED.items() if key != "noResolve"},
        {**CLOSED, "types": ["node"]},
        {**CLOSED, "module": "commonjs"},
        {**CLOSED, "libReplacement": True},
        {
            key: value
            for key, value in CLOSED.items()
            if key != "libReplacement"
        },
        {**CLOSED, "baseUrl": "."},
        {**CLOSED, "paths": {}},
        {**CLOSED, "plugins": []},
        {**CLOSED, "rootDirs": []},
        {**CLOSED, "typeRoots": []},
    ],
)
def test_a_compiler_that_may_resolve_more_is_not_closed(
    compiler: JsonValue,
) -> None:
    assert not closed_resolution(compiler)


def test_a_config_listing_only_tracked_files_stands_alone() -> None:
    assert standalone_config(CONFIG, LISTING)
    assert standalone_config({**CONFIG, "include": []}, LISTING)
    assert standalone(LISTING, CONFIG)


@pytest.mark.parametrize(
    "config",
    [
        None,
        Malformed("bad"),
        {**CONFIG, "extends": "./base.json"},
        {**CONFIG, "references": []},
        {**CONFIG, "include": ["src"]},
        {key: value for key, value in CONFIG.items() if key != "files"},
        {**CONFIG, "files": "src/a.ts"},
        {**CONFIG, "files": []},
        {**CONFIG, "files": ["src/a.ts", 1]},
        {**CONFIG, "files": ["src/a.ts", "src/c.ts"]},
        {**CONFIG, "compilerOptions": {**CLOSED, "noResolve": False}},
    ],
)
def test_a_config_reaching_past_its_listed_files_does_not_stand_alone(
    config: Mapping[str, JsonValue] | Malformed | None,
) -> None:
    assert not standalone_config(config, LISTING)
    assert not standalone(LISTING, config)


@pytest.mark.parametrize(
    "listing",
    [
        LISTING[1:],
        LISTING + FrozenList((File("src/link.ts", "120000 d"),)),
        LISTING + FrozenList((File("node_modules/x/index.ts", "100644 e"),)),
        LISTING + FrozenList((File("src/node_modules/x.ts", "100644 f"),)),
    ],
)
def test_a_listing_without_a_plain_root_compiler_config_does_not_stand_alone(
    listing: FrozenList[File],
) -> None:
    assert standalone_config(CONFIG, listing)
    assert not standalone(listing, CONFIG)


def test_inputs_key_tests_by_mode_and_other_files_by_blob() -> None:
    files = (File("src/a.test.ts", "100644 aa"), File("src/b.ts", "100755 bb"))
    assert source_candidate_inputs(files) == units.digest(
        FrozenList(("100644 src/a.test.ts", "100755 bb src/b.ts"))
    )
