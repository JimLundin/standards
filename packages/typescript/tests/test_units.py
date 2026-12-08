import json
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.git_index import Entry, File, Snapshot
from checks.base.values import required
from checks.plan.declaration import Command, Sources, Unit
from checks.plan.keys import Facts, keys
from checks.plan.units import pins_of
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import exception_document, load_suites, tsconfig
lazy from checks.base.sides import Language
lazy from checks.plan import declaration
lazy from checks.plan.results import Tier

from standards_typescript.rules.source_candidate import source_candidate
from standards_typescript.rules.typescript_format import workspace_format
from tests.texts import manifests

ROOT = "/work"


PINS = "# The versions.\nNODE=26.13.1\nDX=0.7.10\nnot a pin\n"


SUITES = """
[[suite]]
name = "scrub"
command = ["tools/scrub.py", "--check"]
[[suite.when]]
tier = "commit"
paths = ["tools/scrub.py", "docs/**/*.txt"]

[[suite]]
name = "wasm"
command = ["tools/wasm.sh"]
[[suite.when]]
tier = "commit"
packages = ["client"]

[[suite]]
name = "browser"
command = ["tools/e2e.sh"]
tools = ["NODE"]
owns = ["web/**", "crates/app/web/**"]
[[suite.when]]
tier = "step"
packages = ["app"]
paths = ["tools/e2e.sh", "fixtures/**"]
[[suite.when]]
tier = "release"
"""


TRUE = Command(FrozenList(("true",)))


TSCONFIG = (
    '{"files":["app.ts"],"compilerOptions":{"types":[],"noResolve":true,'
    '"module":"esnext","libReplacement":false}}'
)


def snapshot(files: Mapping[str, str]) -> Snapshot:
    entries = FrozenList(
        Entry(
            path, "120000" if path == "CLAUDE.md" else "100644", f"{blob:0<40}"
        )
        for path, blob in files.items()
    )
    return Snapshot(ROOT, "", "tree", entries, entries, FrozenList())


def files_of(files: Mapping[str, str]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}")
        for entry in snapshot(files).worktree
    )


@dataclass(frozen=True, slots=True)
class Given:
    language: Language = "rust"
    tier: Tier = "commit"
    standards: str = "tree"
    toolchain: str = "cargo 1.95.0-nightly"
    generated: str = ""
    exceptions: str | None = None
    config: str = ""
    pins: str = PINS
    suites: str = SUITES


def labelled(
    files: Mapping[str, str], declared: Sequence[Unit], given: Given
) -> FrozenOrderedDict[str, str]:
    pins = pins_of(given.pins)
    loaded = load_suites(
        given.suites, given.language, FrozenList(), FrozenList(pins)
    )
    facts = Facts(
        given.language,
        given.tier,
        given.standards,
        given.toolchain,
        given.generated,
        FrozenOrderedDict(),
        exception_document(given.exceptions),
    )
    context = declaration.Context(
        ROOT, "/standards", pins, snapshot(files), "/logs"
    )
    taken = keys(facts, context, declared, loaded)
    assert not taken.errors
    return FrozenOrderedDict(
        (f"{check} {scope}", unit_key)
        for (check, scope), unit_key in taken.keys.items()
    )


def measurement_keys(
    files: Mapping[str, str], *, generated: str = ""
) -> FrozenOrderedDict[str, str]:
    candidate = source_candidate(files_of(files), tsconfig(TSCONFIG))
    api = Unit(
        "api",
        "commit",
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
