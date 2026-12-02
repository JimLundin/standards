from pathlib import Path
from typing import cast
lazy from collections.abc import Iterable, Sequence

from ordered import FrozenList, FrozenOrderedSet
lazy import pygit2
lazy from pygit2.enums import FileMode, FileStatus, RepositoryOpenFlag

from checks.base.git_index import Entry, Snapshot, path_bytes
from checks.runtime.process import run
lazy from checks.runtime.process import ProcessResult

IDENTITY = FrozenList((
    "-c",
    "user.name=standards",
    "-c",
    "user.email=checks@standards.invalid",
))
SHEBANG = b"#!/"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

type Sides = tuple[
    pygit2.IndexEntry | None, pygit2.IndexEntry | None, pygit2.IndexEntry | None
]


def git(directory: str, *arguments: str) -> ProcessResult:
    return run("git", "-C", directory, *IDENTITY, *arguments)


def entry(item: pygit2.IndexEntry, stage: int = 0) -> Entry:
    return Entry(str(item.path), f"{item.mode:06o}", str(item.id), stage)


def unmerged(index: pygit2.Index) -> FrozenList[Entry]:
    conflicts = cast("Iterable[Sides] | None", index.conflicts)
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


def untracked_repositories(repository: pygit2.Repository) -> FrozenList[str]:
    return FrozenList(
        path.removesuffix("/")
        for path, status in repository.status(untracked_files="all").items()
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


def add_folder(
    repository: pygit2.Repository, index: pygit2.Index, path: str
) -> None:
    folder = Path(repository.workdir, path)
    commit = commit_of(folder)
    if commit is not None:
        index.add(pygit2.IndexEntry(path, commit, FileMode.COMMIT))
        return
    for name in sorted(child.name for child in folder.iterdir()):
        if name != ".git":
            add_path(repository, index, f"{path}/{name}")


def add_path(
    repository: pygit2.Repository, index: pygit2.Index, path: str
) -> None:
    found = Path(repository.workdir, path)
    if repository.path_is_ignored(path):
        return
    if found.is_dir() and not found.is_symlink():
        add_folder(repository, index, path)
    else:
        index.add(path)


def add_links(repository: pygit2.Repository, index: pygit2.Index) -> None:
    for path in untracked_repositories(repository):
        add_path(repository, index, path)


def add_worktree(repository: pygit2.Repository, index: pygit2.Index) -> None:
    try:
        index.add_all()
    except pygit2.GitError:
        add_links(repository, index)
        index.add_all()


def prefix_of(root: str, directory: str) -> str:
    inside = Path(directory).resolve().relative_to(Path(root).resolve())
    return "".join(f"{part}/" for part in inside.parts)


def tree_of(
    repository: pygit2.Repository,
    top: str,
    worktree: Sequence[Entry],
    prefix: str,
) -> str:
    if not prefix:
        return top
    if not any(listed.path.startswith(prefix) for listed in worktree):
        return EMPTY_TREE
    folder = prefix.removesuffix("/")
    return str(repository.revparse_single(f"{top}:{folder}").id)


def ignored(
    repository: pygit2.Repository, tracked: Iterable[Entry]
) -> FrozenList[str]:
    return FrozenList(
        path
        for path in FrozenOrderedSet(listed.path for listed in tracked)
        if repository.path_is_ignored(path)
    )


def snapshot(directory: str) -> Snapshot | None:
    found = pygit2.discover_repository(directory)
    if found is None:
        return None
    repository = pygit2.Repository(str(found))
    if repository.is_bare:
        return None
    root = Path(repository.workdir).as_posix()
    prefix = prefix_of(root, directory)
    index = repository.index
    before = entries(index)
    add_worktree(repository, index)
    worktree = entries(index)
    top = str(index.write_tree())
    return Snapshot(
        root,
        prefix,
        tree_of(repository, top, worktree, prefix),
        before,
        worktree,
        ignored(repository, before),
    )


def scripts(root: str, among: Iterable[Entry]) -> FrozenOrderedSet[str]:
    repository = pygit2.Repository(root)
    return FrozenOrderedSet(
        listed.path
        for listed in among
        for blob in (repository.get(listed.blob),)
        if isinstance(blob, pygit2.Blob) and blob.data.startswith(SHEBANG)
    )
