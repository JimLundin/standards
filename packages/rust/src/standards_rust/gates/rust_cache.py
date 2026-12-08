import json
import os
from argparse import ArgumentParser
from dataclasses import dataclass
from pathlib import Path
lazy from collections.abc import Sequence

from checks.base.schema import valid
from checks.base.values import Outcome
from checks.runtime.decoder import decode_json
from checks.runtime.git import changed_since, git, listed, resolved, root_of
from checks.runtime.package import Subcommand, Write
from checks.runtime.process import run
from ordered.types import FrozenList

from standards_rust.rules.target_cache import (
    BUILT_FROM,
    LOCK,
    SETTLED,
    TARGET,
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
    recorded,
    reused,
    settled_paths,
    stamped_commit,
    toolchain_digest,
    unchanged_config,
    unrecorded,
)

type Times = tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class Reuse:
    root: str
    commit: str
    changed: FrozenList[str]
    settled: FrozenList[str]


def built_from(folder: Path) -> str | None:
    found = folder / BUILT_FROM
    return found.read_text(encoding="utf-8") if found.is_file() else None


def has_commit(directory: str, commit: str) -> bool:
    return resolved(directory, commit) is not None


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
    root = root_of(directory)
    ensured(absent(target, commit), condition=root is not None)
    found = root or directory
    ensured(absent(target, commit), condition=known(found, commit))
    changed = changed_since(found, commit)
    unchanged_config(commit, changed)
    return Reuse(found, commit, changed, settled_paths(listed(found), changed))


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


def restore(directory: str, target: str) -> Outcome:
    try:
        reuse = planned(directory, target)
        redated(reuse)
    except FullBuildError as stop:
        return Outcome(full_build(stop.reason))
    return Outcome(reused(target, reuse.commit, reuse.changed))


def record(directory: str, target: str) -> Outcome:
    folder = Path(directory, target)
    commit = resolved(directory, "HEAD")
    if not folder.is_dir() or commit is None:
        return Outcome(FrozenList((unrecorded(target),)), 1)
    _ = (folder / BUILT_FROM).write_text(f"{commit}\n", encoding="utf-8")
    return Outcome(FrozenList((recorded(target, commit),)))


def contents(directory: str, name: str) -> bytes:
    found = Path(directory, name)
    return found.read_bytes() if found.is_file() else b""


def compiler(directory: str) -> str:
    try:
        done = run("rustc", "-V", cwd=directory)
    except OSError as error:
        raise NoCompilerError(str(error)) from error
    return compiler_version(done.returncode, done.stdout, done.stderr)


def keyed(directory: str, prefix: str) -> Outcome:
    try:
        version = compiler(directory)
    except NoCompilerError as stop:
        return Outcome(FrozenList((no_compiler(stop.reason),)), 1)
    files = FrozenList(contents(directory, name) for name in TOOLCHAIN_FILES)
    lock = digest(contents(directory, LOCK))
    return Outcome(cache_keys(prefix, toolchain_digest(version, files), lock))


@dataclass(frozen=True, slots=True)
class Dating:
    mode: str
    target: str


@dataclass(frozen=True, slots=True)
class Keying:
    prefix: str


def told(write: Write, done: Outcome) -> int:
    _ = write("".join(f"{line}\n" for line in done.lines))
    return done.status


def date_target(given: Sequence[str], out: Write, _err: Write) -> int:
    parser = ArgumentParser(prog="checks mtimes", allow_abbrev=False)
    _ = parser.add_argument("mode", choices=("restore", "record"))
    _ = parser.add_argument("target", nargs="?", default=TARGET)
    parsed = vars(parser.parse_args(given))
    asked = valid(decode_json(json.dumps(parsed), Dating))
    restoring = asked.mode == "restore"
    target = asked.target
    done = restore(".", target) if restoring else record(".", target)
    return told(out, done)


def target_key(given: Sequence[str], out: Write, err: Write) -> int:
    parser = ArgumentParser(prog="checks target-key", allow_abbrev=False)
    _ = parser.add_argument("prefix")
    parsed = vars(parser.parse_args(given))
    asked = valid(decode_json(json.dumps(parsed), Keying))
    done = keyed(".", asked.prefix)
    return told(err if done.status else out, done)


COMMANDS = FrozenList((
    Subcommand(
        "mtimes",
        "restore|record [TARGET]: date a cached Rust target's sources",
        date_target,
    ),
    Subcommand(
        "target-key",
        "PREFIX: print a cached Rust target's key and its key family",
        target_key,
    ),
))
