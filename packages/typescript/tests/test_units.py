import json
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.values import required
from checks.plan.declaration import Sources, Unit
from ordered.types import FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import manifests, tsconfig
from standards_testkit.keyed import TRUE
from standards_testkit.planned import labelled
from standards_testkit.unit_keys import Given, files_of

from standards_typescript.rules.source_candidate import source_candidate
from standards_typescript.rules.typescript_format import workspace_format

TSCONFIG: Final = (
    '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
    '"module":"esnext","libReplacement":false}}'
)


def measurement_keys(
    files: Mapping[str, str], *, generated: str = ""
) -> FrozenOrderedDict[str, str]:
    candidate = source_candidate(files_of(files), tsconfig(TSCONFIG))
    api = Unit(
        "api",
        "project",
        TRUE,
        sources=Sources("", bool, bool, lambda _: candidate),
    )
    given = Given("typescript", generated=generated, suites="")
    return FrozenOrderedDict(
        (scope, unit_key)
        for unit, unit_key in labelled(files, (api,), given).items()
        for _, _, scope in (unit.partition(" "),)
    )


def test_an_isolated_test_edit_only_changes_the_full_measurement_key() -> None:
    files = {"app.ts": "a1", "app.spec.ts": "a2", "tsconfig.json": "a3"}
    before = measurement_keys(files)
    after = measurement_keys({**files, "app.spec.ts": "b2"})
    assert required(before, ".") != required(after, ".")
    assert required(before, "@sources") == required(after, "@sources")


def test_measurement_source_keys_include_test_paths_and_other_inputs() -> None:
    files = {"app.ts": "a1", "app.spec.ts": "a2", "tsconfig.json": "a3"}
    before = required(measurement_keys(files), "@sources")
    after = (
        measurement_keys({**files, "another.spec.ts": "a4"}),
        measurement_keys({**files, "app.ts": "b1"}),
        measurement_keys({**files, "tsconfig.json": "b3"}),
        measurement_keys(files, generated="new generated output"),
    )
    assert all(required(keys, "@sources") != before for keys in after)


@pytest.mark.parametrize(
    ("path", "manifest", "patterns"),
    [
        ("packages/.internal/package.json", '{"name":"ui"}', ["packages/*"]),
        ("packages/node_modules/package.json", '{"name":"ui"}', ["packages/*"]),
        ("packages/ui/package.json", '{"name":"core"}', ["packages/*"]),
        ("packages/ui/package.json", '{"name":42}', ["packages/*"]),
        ("packages/ui/package.json", "invalid", ["packages/*"]),
        ("packages/ui/package.json", '{"name":"ui"}', ["packages/**"]),
    ],
)
def test_typescript_format_keeps_unproven_members_on_the_workspace_key(
    path: str, manifest: str, patterns: Sequence[str]
) -> None:
    texts = FrozenOrderedDict({
        "package.json": json.dumps({"workspaces": patterns}),
        "packages/core/package.json": '{"name":"core"}',
        path: manifest,
    })
    files = files_of(FrozenOrderedDict((file, "a1") for file in texts))
    formatting = workspace_format(files, manifests(texts))
    workspace = FrozenOrderedSet((".",))
    assert FrozenOrderedSet(formatting.scopes) <= workspace
    assert FrozenOrderedSet(formatting.owners.values()) <= workspace
