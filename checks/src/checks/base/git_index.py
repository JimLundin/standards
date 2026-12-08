from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
lazy from collections.abc import Container, Sequence

from ordered.types import FrozenList


@dataclass(frozen=True, slots=True)
class File:
    path: str
    blob: str

    @property
    def mode(self) -> str:
        mode, _, _ = self.blob.partition(" ")
        return mode


def parse_record(record: str) -> File:
    stat, _, path = record.partition("\t")
    if not path:
        message = "Git index record has no path"
        raise ValueError(message)
    mode, blob, _ = stat.split()
    return File(path, f"{mode} {blob}")


def listing(text: str) -> FrozenList[File]:
    return FrozenList(
        parse_record(record) for record in text.split("\0") if record
    )


@dataclass(frozen=True, slots=True)
class Entry:
    path: str
    mode: str
    blob: str
    stage: int = 0


@dataclass(frozen=True, slots=True)
class Snapshot:
    root: str
    prefix: str
    tree: str
    index: FrozenList[Entry]
    worktree: FrozenList[Entry]
    ignored: FrozenList[str]


def path_bytes(path: str) -> bytes:
    return path.encode(errors="surrogateescape")


def records(entries: Sequence[Entry]) -> bytes:
    return b"".join(
        b"%s %s %d\t%s\0"
        % (
            entry.mode.encode(),
            entry.blob.encode(),
            entry.stage,
            path_bytes(entry.path),
        )
        for entry in entries
    )


def project_ignored(taken: Snapshot) -> FrozenList[str]:
    return FrozenList(
        path.removeprefix(taken.prefix)
        for path in taken.ignored
        if path.startswith(taken.prefix)
    )


def project(taken: Snapshot) -> FrozenList[Entry]:
    return FrozenList(
        replace(entry, path=entry.path.removeprefix(taken.prefix))
        for entry in taken.worktree
        if entry.path.startswith(taken.prefix)
    )


def project_entries(taken: Snapshot | None) -> FrozenList[Entry]:
    return project(taken) if taken else FrozenList()


def matching(paths: Sequence[str], globs: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        path for path in paths if any(fnmatchcase(path, glob) for glob in globs)
    )


def listed(taken: Snapshot | None, globs: Sequence[str]) -> FrozenList[str]:
    if taken is None:
        return FrozenList()
    return matching(FrozenList(entry.path for entry in project(taken)), globs)


def excluded(reference: str, references: Container[str]) -> FrozenList[str]:
    return FrozenList((f"^{reference}",) if reference in references else ())
