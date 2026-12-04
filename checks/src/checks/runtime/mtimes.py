import os
from dataclasses import dataclass
from pathlib import Path
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.rules.rust.target_cache import (
    BUILT_FROM,
    LOCK,
    SETTLED,
    TOOLCHAIN_FILES,
    FullBuildError,
    NoCompilerError,
    absent,
    cache_keys,
    compiler_version,
    digest,
    ensured,
    full_build,
    no_compiler,
    nul_separated,
    recorded,
    reused,
    settled_paths,
    stamped_commit,
    toolchain_digest,
    unchanged_config,
    unrecorded,
)
from checks.runtime.git import git
from checks.runtime.process import run
lazy from checks.runtime.process import ProcessResult

type Times = tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class Reuse:
    root: str
    commit: str
    changed: FrozenList[str]
    settled: FrozenList[str]


@dataclass(frozen=True, slots=True)
class Told:
    lines: FrozenList[str]
    status: int = 0


def built_from(folder: Path) -> str | None:
    found = folder / BUILT_FROM
    return found.read_text(encoding="utf-8") if found.is_file() else None


def output_of(done: ProcessResult, reason: str) -> str:
    ensured(reason, condition=done.returncode == 0)
    return done.stdout


def has_commit(directory: str, commit: str) -> bool:
    found = git(directory, "cat-file", "-e", f"{commit}^{{commit}}")
    return found.returncode == 0


def fetched(directory: str, commit: str) -> bool:
    fetch = ("fetch", "-q", "--no-tags", "--depth=1", "origin", commit)
    done = git(directory, *fetch)
    return done.returncode == 0 and has_commit(directory, commit)


def known(directory: str, commit: str) -> bool:
    return has_commit(directory, commit) or fetched(directory, commit)


def planned(directory: str, target: str) -> Reuse:
    folder = Path(directory, target)
    ensured(f"no restored {target}", condition=folder.is_dir())
    commit = stamped_commit(target, built_from(folder))
    shown = git(directory, "rev-parse", "--show-toplevel")
    root = output_of(shown, absent(target, commit)).strip()
    ensured(absent(target, commit), condition=known(root, commit))
    diff = git(root, "diff", "--name-only", "-z", "--no-renames", commit)
    changed = nul_separated(
        output_of(diff, f"git diff against {commit} failed")
    )
    unchanged_config(commit, changed)
    listed = output_of(git(root, "ls-files", "-z"), "git ls-files failed")
    return Reuse(
        root, commit, changed, settled_paths(nul_separated(listed), changed)
    )


def existing(root: str, paths: Sequence[str]) -> FrozenList[Path]:
    return FrozenList(
        located
        for path in paths
        if (located := Path(root, path)).is_symlink() or located.exists()
    )


def dated(root: str, paths: Sequence[str], times: Times) -> None:
    for located in existing(root, paths):
        os.utime(located, times, follow_symlinks=False)


def redated(reuse: Reuse) -> None:
    try:
        dated(reuse.root, reuse.changed, None)
        dated(reuse.root, reuse.settled, (SETTLED, SETTLED))
    except OSError as error:
        message = f"re-dating failed: {error}"
        raise FullBuildError(message) from error


def restore(directory: str, target: str) -> Told:
    try:
        reuse = planned(directory, target)
        redated(reuse)
    except FullBuildError as stop:
        return Told(full_build(stop.reason))
    return Told(reused(target, reuse.commit, reuse.changed))


def record(directory: str, target: str) -> Told:
    folder = Path(directory, target)
    head = git(directory, "rev-parse", "HEAD")
    if not folder.is_dir() or head.returncode != 0:
        return Told(FrozenList((unrecorded(target),)), 1)
    commit = head.stdout.strip()
    _ = (folder / BUILT_FROM).write_text(f"{commit}\n", encoding="utf-8")
    return Told(FrozenList((recorded(target, commit),)))


def contents(directory: str, name: str) -> bytes:
    found = Path(directory, name)
    return found.read_bytes() if found.is_file() else b""


def compiler(directory: str) -> str:
    try:
        done = run("rustc", "-V", cwd=directory)
    except OSError as error:
        raise NoCompilerError(str(error)) from error
    return compiler_version(done.returncode, done.stdout, done.stderr)


def keyed(directory: str, prefix: str) -> Told:
    try:
        version = compiler(directory)
    except NoCompilerError as stop:
        return Told(FrozenList((no_compiler(stop.reason),)), 1)
    files = FrozenList(contents(directory, name) for name in TOOLCHAIN_FILES)
    lock = digest(contents(directory, LOCK))
    return Told(cache_keys(prefix, toolchain_digest(version, files), lock))
