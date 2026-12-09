import os
import re
from pathlib import Path
from typing import cast
lazy from collections.abc import Iterable, Sequence

import pygit2
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from pygit2.enums import FileMode, FileStatus, RepositoryOpenFlag

from checks.base.git_index import Entry, Snapshot, path_bytes
from checks.runtime.process import run
lazy from checks.runtime.process import ProcessResult

type Repository = pygit2.Repository
type Sides = tuple[
    pygit2.IndexEntry | None, pygit2.IndexEntry | None, pygit2.IndexEntry | None
]

NAME = "standards"
EMAIL = "checks@standards.invalid"
IDENTITY = FrozenList(("-c", f"user.name={NAME}", "-c", f"user.email={EMAIL}"))
OID = re.compile(r"[0-9a-f]{40}")
UNWRITABLE = (pygit2.GitError, OSError)
FORCE = True
SWAP_ATTEMPTS = 100
PENDING = "refs/notes/pending/"
SHEBANG = b"#!/"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(directory: str, *arguments: str) -> ProcessResult:
    return run("git", "-C", directory, *IDENTITY, *arguments)


def repository(directory: str) -> Repository | None:
    found = pygit2.discover_repository(directory)
    return pygit2.Repository(found) if found else None


def resolved(directory: str, revision: str) -> str | None:
    repo = repository(directory)
    if repo is None:
        return None
    try:
        found = repo.revparse_single(revision).peel(pygit2.Commit)
    except KeyError, ValueError, pygit2.GitError:
        return None
    return str(found.id)


def root_of(directory: str) -> str | None:
    repo = repository(directory)
    if repo is None or repo.is_bare:
        return None
    return Path(repo.workdir).as_posix()


def changed_since(root: str, commit: str) -> FrozenList[str]:
    repo = pygit2.Repository(root)
    tree = repo.revparse_single(commit).peel(pygit2.Tree)
    staged = tree.diff_to_index(repo.index)
    unstaged = repo.index.diff_to_workdir()
    return FrozenList(
        FrozenOrderedSet(
            path
            for diff in (staged, unstaged)
            for delta in diff.deltas
            for path in (str(delta.old_file.path), str(delta.new_file.path))
        )
    )


def listed(root: str) -> FrozenList[str]:
    return FrozenList(
        FrozenOrderedSet(
            str(entry.path)
            for entry in cast(
                "Iterable[pygit2.IndexEntry]", pygit2.Repository(root).index
            )
        )
    )


def top(repo: Repository) -> str:
    return repo.path if repo.is_bare else repo.workdir


def origin_of(repo: Repository) -> str:
    urls = (remote.url for remote in repo.remotes if remote.name == "origin")
    return next(urls, None) or repo.path


def has_remote(repo: Repository, name: str) -> bool:
    return name in repo.remotes.names()


def paths(tree: pygit2.Tree, prefix: str = "") -> FrozenList[str]:
    return FrozenList(
        path
        for entry in tree
        for path in (
            paths(entry, f"{prefix}{entry.name}")
            if isinstance(entry, pygit2.Tree)
            else (f"{prefix}{entry.name}",)
        )
    )


def annotated(repo: Repository, ref: str) -> FrozenList[str] | None:
    try:
        tree = repo.revparse_single(ref).peel(pygit2.Tree)
    except KeyError:
        return FrozenList()
    except pygit2.GitError:
        return None
    return FrozenList(path for path in paths(tree) if OID.fullmatch(path))


def noted(
    repo: Repository, old: pygit2.Reference | None, key: str, message: str
) -> pygit2.Oid:
    who = pygit2.Signature(NAME, EMAIL)
    pending = f"{PENDING}{os.getpid()}"
    if old is not None:
        _ = repo.references.create(pending, old.target)
    _ = repo.create_note(message, who, who, key, pending, FORCE)
    new = repo.revparse_single(pending).id
    repo.references.delete(pending)
    return new


def swap(repo: Repository, ref: str, key: str, message: str) -> None:
    old = repo.references.get(ref)
    new = noted(repo, old, key, message)
    _ = (
        old.set_target(new)
        if old is not None
        else repo.references.create(ref, new)
    )


def annotate(
    repo: Repository,
    ref: str,
    key: str,
    message: str,
    attempts: int = SWAP_ATTEMPTS,
) -> bool:
    try:
        swap(repo, ref, key, message)
    except UNWRITABLE:
        return attempts > 1 and annotate(repo, ref, key, message, attempts - 1)
    return True


def entry(item: pygit2.IndexEntry, stage: int = 0) -> Entry:
    return Entry(str(item.path), f"{item.mode:06o}", str(item.id), stage)


def unmerged(index: pygit2.Index) -> FrozenList[Entry]:
    conflicts: Iterable[Sides] | None = cast(
        "Iterable[Sides] | None", index.conflicts
    )
    return FrozenList(
        entry(side, stage)
        for conflict in conflicts or ()
        for stage, side in enumerate(conflict, start=1)
        if side is not None
    )


def entries(index: pygit2.Index) -> FrozenList[Entry]:
    sides = unmerged(index)
    split = FrozenOrderedSet(side.path for side in sides)
    merged = FrozenList(
        entry(item)
        for item in cast("Iterable[pygit2.IndexEntry]", index)
        if item.path not in split
    )
    return FrozenList(
        sorted(
            merged + sides,
            key=lambda listed: (path_bytes(listed.path), listed.stage),
        )
    )


def untracked_repositories(repo: Repository) -> FrozenList[str]:
    return FrozenList(
        path.removesuffix("/")
        for path, status in repo.status(untracked_files="all").items()
        if status == FileStatus.WT_NEW and path.endswith("/")
    )


def commit_of(folder: Path) -> pygit2.Oid | None:
    if not (folder / ".git").exists():
        return None
    try:
        inner = pygit2.Repository(str(folder), RepositoryOpenFlag.NO_SEARCH)
    except pygit2.GitError, OSError:
        return None
    return inner.revparse_single("HEAD").id


def add_folder(repo: Repository, index: pygit2.Index, path: str) -> None:
    folder = Path(repo.workdir, path)
    commit = commit_of(folder)
    if commit is not None:
        index.add(pygit2.IndexEntry(path, commit, FileMode.COMMIT))
        return
    names = sorted(
        child.name for child in folder.iterdir() if child.name != ".git"
    )
    for name in names:
        add_path(repo, index, f"{path}/{name}")


def add_path(repo: Repository, index: pygit2.Index, path: str) -> None:
    found = Path(repo.workdir, path)
    if repo.path_is_ignored(path):
        return
    if found.is_dir(follow_symlinks=False):
        add_folder(repo, index, path)
    else:
        index.add(path)


def add_links(repo: Repository, index: pygit2.Index) -> None:
    for path in untracked_repositories(repo):
        add_path(repo, index, path)


def add_worktree(repo: Repository, index: pygit2.Index) -> None:
    try:
        index.add_all()
    except pygit2.GitError:
        add_links(repo, index)
        index.add_all()


def prefix_of(root: str, directory: str) -> str:
    inside = Path(directory).resolve().relative_to(Path(root).resolve())
    return "".join(f"{part}/" for part in inside.parts)


def tree_of(
    repo: Repository, whole: str, worktree: Sequence[Entry], prefix: str
) -> str:
    if not prefix:
        return whole
    if not any(listed.path.startswith(prefix) for listed in worktree):
        return EMPTY_TREE
    folder = prefix.removesuffix("/")
    return str(repo.revparse_single(f"{whole}:{folder}").id)


def ignored(repo: Repository, tracked: Iterable[Entry]) -> FrozenList[str]:
    return FrozenList(
        path
        for path in FrozenOrderedSet(listed.path for listed in tracked)
        if repo.path_is_ignored(path)
    )


def snapshot(directory: str) -> Snapshot | None:
    repo = repository(directory)
    if repo is None or repo.is_bare:
        return None
    root = Path(repo.workdir).as_posix()
    prefix = prefix_of(root, directory)
    index = repo.index
    before = entries(index)
    add_worktree(repo, index)
    worktree = entries(index)
    whole = str(index.write_tree())
    return Snapshot(
        root,
        prefix,
        tree_of(repo, whole, worktree, prefix),
        before,
        worktree,
        ignored(repo, before),
    )


def worktree(directory: str) -> Snapshot | None:
    try:
        return snapshot(directory)
    except KeyError, pygit2.GitError:
        return None


def headed(blobs: Iterable[tuple[str, bytes]]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, first.decode(errors="replace"))
        for path, data in blobs
        if data.startswith(SHEBANG)
        for first in data.splitlines()[:1]
    )


def shebangs(root: str, among: Iterable[Entry]) -> FrozenOrderedDict[str, str]:
    repo = pygit2.Repository(root)
    return headed(
        (listed.path, blob.data)
        for listed in among
        for blob in (repo.get(listed.blob),)
        if isinstance(blob, pygit2.Blob)
    )


def scripts(root: str, among: Iterable[Entry]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(shebangs(root, among))


def tracks_modes(root: str) -> bool:
    try:
        return pygit2.Repository(root).config.get_bool("core.filemode")
    except KeyError:
        return True


def blob_name(path: str) -> str | None:
    if not Path(path).is_file():
        return None
    return str(pygit2.hashfile(path))
