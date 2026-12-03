import re
from pathlib import PurePosixPath
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedSet

BUILT_FROM = ".built-from"
TARGET = "target"
SETTLED = 946_684_800
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
CONFIG_FILES = FrozenOrderedSet((
    "Cargo.toml",
    "Cargo.lock",
    "build.rs",
    "rust-toolchain.toml",
    "rust-toolchain",
    "clippy.toml",
    ".clippy.toml",
))
CONFIG_FOLDER = ".cargo"


class FullBuildError(Exception):
    reason: str

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def ensured(reason: str, *, condition: bool) -> None:
    if not condition:
        raise FullBuildError(reason)


def build_config(path: str) -> bool:
    located = PurePosixPath(path)
    return located.name in CONFIG_FILES or CONFIG_FOLDER in located.parent.parts


def nul_separated(text: str) -> FrozenList[str]:
    return FrozenList(name for name in text.split("\0") if name)


def stamped_commit(target: str, stamp: str | None) -> str:
    commit = (stamp or "").strip()
    ensured(
        f"{target}/{BUILT_FROM} holds no commit",
        condition=COMMIT.fullmatch(commit) is not None,
    )
    return commit


def absent(target: str, commit: str) -> str:
    return f"{target}/{BUILT_FROM} names {commit}, absent from the checkout"


def unchanged_config(commit: str, changed: Sequence[str]) -> None:
    config = FrozenList(path for path in changed if build_config(path))
    ensured(f"{', '.join(config)} changed since {commit}", condition=not config)


def settled_paths(
    listed: Sequence[str], changed: Sequence[str]
) -> FrozenList[str]:
    moved = FrozenOrderedSet(changed)
    return FrozenList(path for path in listed if path not in moved)


def full_build(reason: str) -> FrozenList[str]:
    return FrozenList((f"mtimes: full build: {reason}",))


def reused(target: str, commit: str, changed: Sequence[str]) -> FrozenList[str]:
    return FrozenList((
        (
            f"mtimes: reusing {target} built from {commit},"
            f" {len(changed)} files changed"
        ),
        *changed,
    ))


def recorded(target: str, commit: str) -> str:
    return f"mtimes: {target} built from {commit}"


def unrecorded(target: str) -> str:
    return f"mtimes: no {target} or no commit to record"
