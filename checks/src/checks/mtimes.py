import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.values import Outcome
from checks.git import git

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


@dataclass(frozen=True, slots=True)
class Plan:
    root: str
    commit: str
    changed: FrozenList[str]


def build_config(path: str) -> bool:
    located = PurePosixPath(path)
    return located.name in CONFIG_FILES or CONFIG_FOLDER in located.parent.parts


def nul_separated(text: str) -> FrozenList[str]:
    return FrozenList(name for name in text.split("\0") if name)


def built_from(target: Path) -> str:
    stamp = target / BUILT_FROM
    return stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else ""


def has_commit(directory: str, commit: str) -> bool:
    return (
        git(directory, "cat-file", "-e", f"{commit}^{{commit}}").returncode == 0
    )


def known(directory: str, commit: str) -> bool:
    fetch = ("fetch", "-q", "--no-tags", "--depth=1", "origin", commit)
    return has_commit(directory, commit) or (
        git(directory, *fetch).returncode == 0 and has_commit(directory, commit)
    )


def checkout_with(directory: str, commit: str) -> str | None:
    shown = git(directory, "rev-parse", "--show-toplevel")
    root = shown.stdout.strip()
    return root if shown.returncode == 0 and known(root, commit) else None


def changed_since(directory: str, commit: str) -> FrozenList[str] | None:
    diff = git(directory, "diff", "--name-only", "-z", "--no-renames", commit)
    return nul_separated(diff.stdout) if diff.returncode == 0 else None


def plan(directory: str, target: str) -> Plan | str:
    folder = Path(directory, target)
    if not folder.is_dir():
        return f"no restored {target}"
    commit = built_from(folder)
    if not COMMIT.fullmatch(commit):
        return f"{target}/{BUILT_FROM} holds no commit"
    root = checkout_with(directory, commit)
    if root is None:
        return f"{target}/{BUILT_FROM} names {commit}, absent from the checkout"
    changed = changed_since(root, commit)
    if changed is None:
        return f"git diff against {commit} failed"
    config = FrozenList(path for path in changed if build_config(path))
    if config:
        return f"{', '.join(config)} changed since {commit}"
    return Plan(root, commit, changed)


def date(directory: str, paths: Sequence[str], when: int | None) -> None:
    times = (when, when) if when is not None else None
    for path in paths:
        located = Path(directory, path)
        if located.is_symlink() or located.exists():
            os.utime(located, times, follow_symlinks=False)


def redate(built: Plan) -> str | None:
    listed = git(built.root, "ls-files", "-z")
    if listed.returncode != 0:
        return "git ls-files failed"
    changed = FrozenOrderedSet(built.changed)
    settled = FrozenList(
        path for path in nul_separated(listed.stdout) if path not in changed
    )
    try:
        date(built.root, built.changed, None)
        date(built.root, settled, SETTLED)
    except OSError as error:
        return f"re-dating failed: {error}"
    return None


def full_build(reason: str) -> Outcome:
    return Outcome(FrozenList((f"mtimes: full build: {reason}",)))


def restore(directory: str, target: str) -> Outcome:
    built = plan(directory, target)
    if isinstance(built, str):
        return full_build(built)
    failed = redate(built)
    if failed is not None:
        return full_build(failed)
    reused = (
        f"mtimes: reusing {target} built from {built.commit},"
        f" {len(built.changed)} files changed"
    )
    return Outcome(FrozenList((reused, *built.changed)))


def record(directory: str, target: str) -> Outcome:
    folder = Path(directory, target)
    head = git(directory, "rev-parse", "HEAD")
    if not folder.is_dir() or head.returncode != 0:
        missing = f"mtimes: no {target} or no commit to record"
        return Outcome(FrozenList((missing,)), 1)
    commit = head.stdout.strip()
    stamp = str(folder / BUILT_FROM)
    return Outcome(
        FrozenList((f"mtimes: {target} built from {commit}",)),
        writes=FrozenOrderedDict(((stamp, f"{commit}\n"),)),
    )


def run(arguments: Sequence[str], directory: str) -> Outcome:
    command = next(iter(arguments), "")
    target = next(iter(arguments[1:]), TARGET)
    match command:
        case "restore":
            return restore(directory, target)
        case "record":
            return record(directory, target)
        case _:
            unknown = (
                f"unknown mtimes command {command}; fix: use `restore` or"
                " `record`, with the target folder"
            )
            return Outcome(FrozenList((unknown,)), 2)
