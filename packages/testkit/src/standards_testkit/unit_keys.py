from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from checks.base.git_index import Entry, File, Snapshot
from checks.plan.keys import Facts, keys
from checks.plan.units import pins_of
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.sides import Language
lazy from checks.plan import declaration
lazy from checks.plan.declaration import Unit
lazy from checks.plan.results import Tier

from standards_testkit.helpers import exception_document, load_suites

ROOT = "/work"
FILES = FrozenOrderedDict({
    "Cargo.toml": "a1",
    "Cargo.lock": "a2",
    "README.md": "a3",
    "docs/design.md": "a4",
    "tools/scrub.py": "a5",
    "rust-toolchain.toml": "a6",
    "crates/proto/Cargo.toml": "b1",
    "crates/proto/src/lib.rs": "b2",
    "crates/client/Cargo.toml": "c0",
    "crates/client/src/lib.rs": "c1",
    "crates/client/README.md": "c2",
    "crates/client/tests/data.json": "c3",
    "crates/home/Cargo.toml": "d0",
    "crates/home/src/lib.rs": "d1",
    "crates/home/src/flow/test-flow.toml": "d2",
    "crates/app/Cargo.toml": "e0",
    "crates/app/src/main.rs": "e1",
    "crates/app/tests-e2e/scenarios/hosts.ts": "e2",
    "tools/e2e.sh": "a7",
    "web/package.json": "f1",
    "web/tsconfig.json": "f2",
    "web/src/app.ts": "f3",
    "web/public/icon.png": "f4",
    "fixtures/replay.json": "f5",
    "crates/app/web/data.json": "f6",
    "web/rust-target.inc": "f7",
})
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
    if taken.errors:
        raise AssertionError(taken.errors)
    return FrozenOrderedDict(
        (f"{check} {scope}", unit_key)
        for (check, scope), unit_key in taken.keys.items()
    )


def changed_keys(
    before: Mapping[str, str], after: Mapping[str, str]
) -> FrozenList[str]:
    return FrozenList(
        unit for unit in before if before.get(unit) != after.get(unit)
    )
