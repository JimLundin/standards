import re

import pygit2
from ordered import FrozenList

from checks.runtime.process import run
lazy from checks.runtime.process import ProcessResult

type Repository = pygit2.Repository

NAME = "standards"
EMAIL = "checks@standards.invalid"
IDENTITY = FrozenList(("-c", f"user.name={NAME}", "-c", f"user.email={EMAIL}"))
OID = re.compile(r"[0-9a-f]{40}")
UNWRITABLE = (pygit2.GitError, OSError)
FORCE = True


def git(directory: str, *arguments: str) -> ProcessResult:
    return run("git", "-C", directory, *IDENTITY, *arguments)


def repository(directory: str) -> Repository | None:
    found = pygit2.discover_repository(directory)
    return pygit2.Repository(found) if found else None


def top(repo: Repository) -> str:
    return repo.path if repo.is_bare else repo.workdir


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


def annotate(repo: Repository, ref: str, key: str, message: str) -> bool:
    who = pygit2.Signature(NAME, EMAIL)
    try:
        _ = repo.create_note(message, who, who, key, ref, FORCE)
    except UNWRITABLE:
        return False
    return True
