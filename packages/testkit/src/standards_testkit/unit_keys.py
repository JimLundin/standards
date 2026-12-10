from dataclasses import field
from typing import Final, final
lazy from collections.abc import Mapping

from checks.base.git_index import Entry, File, Snapshot
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
lazy from checks.base.pins import Pins
lazy from checks.base.sides import Language

from standards_testkit.keyed import VERSIONS

ROOT: Final = "/work"
FILES: Final = FrozenOrderedDict({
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
SUITES: Final = """
[[check]]
name = "scrub"
command = ["tools/scrub.py", "--check"]
paths = ["tools/scrub.py", "docs/**/*.txt"]

[[check]]
name = "wasm"
command = ["tools/wasm.sh"]
packages = ["client"]

[[check]]
name = "browser"
command = ["tools/e2e.sh"]
tools = ["NODE"]
owns = ["web/**", "crates/app/web/**"]
packages = ["app"]
paths = ["tools/e2e.sh", "fixtures/**"]
"""


def snapshot(files: Mapping[str, str]) -> Snapshot:
    entries = FrozenList(
        Entry(
            path=path,
            mode="120000" if path == "CLAUDE.md" else "100644",
            blob=f"{blob:0<40}",
        )
        for path, blob in files.items()
    )
    return Snapshot(
        root=ROOT,
        prefix="",
        tree="tree",
        index=entries,
        worktree=entries,
        ignored=FrozenList(),
    )


def files_of(files: Mapping[str, str]) -> FrozenList[File]:
    return FrozenList(
        File(path=entry.path, blob=f"{entry.mode} {entry.blob}")
        for entry in snapshot(files).worktree
    )


@final
@record
class Given:
    language: Language = "rust"
    standards: str = "tree"
    toolchain: str = "cargo 1.95.0-nightly"
    generated: str = ""
    exceptions: str | None = None
    config: str = ""
    pins: Pins = field(default_factory=VERSIONS.copy)
    suites: str = SUITES


def changed_keys(
    before: Mapping[str, str], *, after: Mapping[str, str]
) -> FrozenList[str]:
    return FrozenList(
        unit for unit in before if before.get(unit) != after.get(unit)
    )
