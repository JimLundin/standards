from os import getpid
from pathlib import Path
from re import compile as regex
from typing import Final, assert_never, final
lazy from collections.abc import Iterable, Mapping, Sequence

import pygit2
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import error
from standards_runtime.results import Err, Ok, Result
lazy from pygit2.enums import FileMode, FileStatus, RepositoryOpenFlag

from checks.base.git_index import Entry, Snapshot, path_bytes
from checks.runtime.process import run
lazy from checks.runtime.process import ProcessResult

type Repository = pygit2.Repository
type Sides = Sequence[pygit2.IndexEntry | None]


@final
@error
class UnwritableNotesError(Exception):
    ref: str


NAME: Final = "standards"
EMAIL: Final = "checks@standards.invalid"
IDENTITY: Final = FrozenList((
    "-c",
    f"user.name={NAME}",
    "-c",
    f"user.email={EMAIL}",
))
OID: Final = regex(r"[0-9a-f]{40}")
FORCE: Final = True
SWAP_ATTEMPTS: Final = 100
PENDING: Final = "refs/notes/pending/"
SHEBANG: Final = b"#!/"
EMPTY_TREE: Final = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(
    environment: Mapping[str, str], *arguments: str, directory: str
) -> ProcessResult:
    return run("git", "-C", directory, *IDENTITY, *arguments, env=environment)


def repository(directory: str) -> Repository | None:
    try:
        found = pygit2.discover_repository(directory)
        return pygit2.Repository(found) if found else None
    except pygit2.GitError:
        return None


def resolved(directory: str, *, revision: str) -> str | None:
    repo = repository(directory)
    if repo is None:
        return None
    try:
        found = repo.revparse_single(revision).peel(pygit2.Commit)
    except KeyError, ValueError, pygit2.GitError:
        return None
    return str(found.id)


def index_paths(index: Iterable[pygit2.IndexEntry]) -> FrozenList[str]:
    return FrozenList(FrozenOrderedSet(str(entry.path) for entry in index))


def listed(repo: Repository) -> FrozenList[str]:
    return index_paths(repo.index)


def top(repo: Repository) -> str:
    return repo.path if repo.is_bare else repo.workdir


def origin_of(repo: Repository) -> str:
    urls = (remote.url for remote in repo.remotes if remote.name == "origin")
    return next(urls, None) or repo.path


def has_remote(repo: Repository, *, name: str) -> bool:
    return name in repo.remotes.names()


def paths(tree: pygit2.Tree, *, prefix: str = "") -> FrozenList[str]:
    return FrozenList(
        path
        for entry in tree
        for path in (
            paths(entry, prefix=f"{prefix}{entry.name}")
            if isinstance(entry, pygit2.Tree)
            else (f"{prefix}{entry.name}",)
        )
    )


def annotated(repo: Repository, *, ref: str) -> FrozenList[str] | None:
    try:
        tree = repo.revparse_single(ref).peel(pygit2.Tree)
    except KeyError:
        return FrozenList()
    except pygit2.GitError:
        return None
    return FrozenList(path for path in paths(tree) if OID.fullmatch(path))


def noted(
    repo: Repository,
    *,
    who: pygit2.Signature,
    old: pygit2.Reference | None,
    key: str,
    message: str,
) -> pygit2.Oid:
    pending = f"{PENDING}{getpid()}"
    if old is not None:
        _ = repo.references.create(pending, old.target)
    _ = repo.create_note(message, who, who, key, pending, FORCE)
    new = repo.revparse_single(pending).id
    repo.references.delete(pending)
    return new


def swap(
    repo: Repository, *, who: pygit2.Signature, ref: str, key: str, message: str
) -> None:
    old = repo.references.get(ref)
    new = noted(repo, who=who, old=old, key=key, message=message)
    _ = (
        old.set_target(new)
        if old is not None
        else repo.references.create(ref, new)
    )


def written(
    repo: Repository, *, ref: str, key: str, message: str
) -> Result[None, UnwritableNotesError]:
    try:
        who = pygit2.Signature(NAME, EMAIL)
        swap(repo, who=who, ref=ref, key=key, message=message)
    except pygit2.GitError, OSError:
        return Err(error=UnwritableNotesError(ref=ref))
    return Ok(value=None)


def annotate(
    repo: Repository,
    *,
    ref: str,
    key: str,
    message: str,
    attempts: int = SWAP_ATTEMPTS,
) -> bool:
    match done := written(repo, ref=ref, key=key, message=message):
        case Ok():
            return True
        case Err():
            return attempts > 1 and annotate(
                repo, ref=ref, key=key, message=message, attempts=attempts - 1
            )
        case _:
            assert_never(done)


def entry(item: pygit2.IndexEntry, *, stage: int = 0) -> Entry:
    return Entry(
        path=str(item.path),
        mode=f"{item.mode:06o}",
        blob=str(item.id),
        stage=stage,
    )


def unmerged(index: pygit2.Index) -> FrozenList[Entry]:
    return conflicted(index.conflicts)


def conflicted(conflicts: Iterable[Sides] | None) -> FrozenList[Entry]:
    return FrozenList(
        entry(side, stage=stage)
        for conflict in conflicts or ()
        for stage, side in enumerate(conflict, start=1)
        if side is not None
    )


def entries(index: pygit2.Index) -> FrozenList[Entry]:
    return staged(index, sides=unmerged(index))


def staged(
    index: Iterable[pygit2.IndexEntry], *, sides: Sequence[Entry]
) -> FrozenList[Entry]:
    split = FrozenOrderedSet(side.path for side in sides)
    merged = FrozenList(entry(item) for item in index if item.path not in split)
    return FrozenList(
        sorted(
            (*merged, *sides),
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


def gitlink(folder: Path, *, path: str) -> pygit2.IndexEntry | None:
    commit = commit_of(folder)
    if commit is None:
        return None
    try:
        return pygit2.IndexEntry(path, commit, FileMode.COMMIT)
    except pygit2.GitError:
        return None


def add_folder(repo: Repository, *, index: pygit2.Index, path: str) -> None:
    folder = Path(repo.workdir, path)
    if linked := gitlink(folder, path=path):
        index.add(linked)
        return
    names = sorted(
        child.name for child in folder.iterdir() if child.name != ".git"
    )
    for name in names:
        add_path(repo, index=index, path=f"{path}/{name}")


def add_path(repo: Repository, *, index: pygit2.Index, path: str) -> None:
    found = Path(repo.workdir, path)
    if repo.path_is_ignored(path):
        return
    if found.is_dir(follow_symlinks=False):
        add_folder(repo, index=index, path=path)
    else:
        index.add(path)


def add_links(repo: Repository, *, index: pygit2.Index) -> None:
    for path in untracked_repositories(repo):
        add_path(repo, index=index, path=path)


def add_worktree(repo: Repository, *, index: pygit2.Index) -> None:
    try:
        index.add_all()
    except pygit2.GitError:
        add_links(repo, index=index)
        return index.add_all()


def prefix_of(root: str, *, directory: str) -> str:
    inside = Path(directory).resolve().relative_to(Path(root).resolve())
    return "".join(f"{part}/" for part in inside.parts)


def tree_of(
    repo: Repository, *, whole: str, worktree: Sequence[Entry], prefix: str
) -> str:
    if not prefix:
        return whole
    if not any(listed.path.startswith(prefix) for listed in worktree):
        return EMPTY_TREE
    folder = prefix.removesuffix("/")
    return str(repo.revparse_single(f"{whole}:{folder}").id)


def ignored(repo: Repository, *, tracked: Iterable[Entry]) -> FrozenList[str]:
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
    prefix = prefix_of(root, directory=directory)
    index = repo.index
    before = entries(index)
    add_worktree(repo, index=index)
    worktree = entries(index)
    whole = str(index.write_tree())
    return Snapshot(
        root=root,
        prefix=prefix,
        tree=tree_of(repo, whole=whole, worktree=worktree, prefix=prefix),
        index=before,
        worktree=worktree,
        ignored=ignored(repo, tracked=before),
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


def shebangs(
    root: str, *, among: Iterable[Entry]
) -> FrozenOrderedDict[str, str]:
    repo = repository(root)
    if repo is None:
        return FrozenOrderedDict()
    return headed(
        (listed.path, blob.data)
        for listed in among
        for blob in (repo.get(listed.blob),)
        if isinstance(blob, pygit2.Blob)
    )


def scripts(root: str, *, among: Iterable[Entry]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(shebangs(root, among=among))


def tracks_modes(root: str) -> bool:
    try:
        return pygit2.Repository(root).config.get_bool("core.filemode")
    except KeyError:
        return True
