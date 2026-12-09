import re
from dataclasses import dataclass
from typing import Final, final
lazy from collections.abc import Iterable, Mapping

from ordered.types import FrozenList

from checks.runtime.git import annotate, annotated, git, has_remote, top
lazy from checks.runtime.git import Repository

REF: Final = "refs/notes/checks"
FETCHED: Final = "refs/notes/origin/checks"
REFSPEC: Final = f"+{REF}:{FETCHED}"
UNION: Final = "cat_sort_uniq"
PUSH_ATTEMPTS: Final = 3
REF_ABSENT: Final = 2
KEY: Final = re.compile(r"[0-9a-fA-F]{40}")
USERINFO: Final = re.compile(r"(?<=://)[^/\s]+@")


@final
@dataclass(frozen=True, slots=True)
class Failure:
    operation: str
    diagnostic: str


def redacted(diagnostic: str) -> str:
    return USERINFO.sub("***@", diagnostic).strip()


def attempt(
    repo: Repository,
    environment: Mapping[str, str],
    operation: str,
    *arguments: str,
) -> Failure | None:
    done = git(environment, top(repo), *arguments)
    if done.returncode == 0:
        return None
    return Failure(f"git {operation}", redacted(done.stderr))


def has_origin(repo: Repository) -> bool:
    return has_remote(repo, "origin")


def lookup(repo: Repository) -> FrozenList[str] | None:
    return annotated(repo, REF)


def record(
    repo: Repository, passes: Iterable[tuple[str, str]]
) -> FrozenList[str]:
    return FrozenList(
        key
        for key, message in passes
        if KEY.fullmatch(key) and annotate(repo, REF, key, f"{message}\n")
    )


def probed(
    repo: Repository, environment: Mapping[str, str], failed: Failure
) -> Failure | None:
    probe = git(
        environment, top(repo), "ls-remote", "--exit-code", "origin", REF
    )
    if probe.returncode == REF_ABSENT:
        return None
    told = (failed.diagnostic, redacted(probe.stderr))
    return Failure(failed.operation, "\n".join(filter(None, told)))


def fetch(
    repo: Repository, environment: Mapping[str, str], *, absent_ok: bool = False
) -> Failure | None:
    if not has_origin(repo):
        return None
    failed = attempt(repo, environment, "fetch", "fetch", "origin", REFSPEC)
    if failed is not None:
        return probed(repo, environment, failed) if absent_ok else failed
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    return attempt(repo, environment, "notes merge", *merge)


def pushed(
    repo: Repository, environment: Mapping[str, str], attempts: int
) -> Failure | None:
    failed = attempt(repo, environment, "push", "push", "origin", REF)
    if failed is None:
        return None
    _ = fetch(repo, environment)
    return pushed(repo, environment, attempts - 1) if attempts > 1 else failed


def push(
    repo: Repository,
    environment: Mapping[str, str],
    attempts: int = PUSH_ATTEMPTS,
) -> Failure | None:
    if not has_origin(repo):
        return None
    return pushed(repo, environment, attempts)
