from dataclasses import dataclass
from re import compile as regex
from typing import Final, final
lazy from collections.abc import Iterable, Mapping

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.plan.declaration import Invocation
from checks.runtime.git import IDENTITY, annotate, annotated, has_remote, top
from checks.runtime.process import SUBPROCESSES
lazy from checks.plan.declaration import Finished, Tools
lazy from checks.runtime.git import Repository

REF: Final = "refs/notes/checks"
FETCHED: Final = "refs/notes/origin/checks"
REFSPEC: Final = f"+{REF}:{FETCHED}"
UNION: Final = "cat_sort_uniq"
PUSH_ATTEMPTS: Final = 3
REF_ABSENT: Final = 2
KEY: Final = regex(r"[0-9a-fA-F]{40}")
USERINFO: Final = regex(r"(?<=://)[^/\s]+@")


@final
@dataclass(frozen=True, slots=True)
class Failure:
    operation: str
    diagnostic: str


def redacted(diagnostic: str) -> str:
    return USERINFO.sub("***@", diagnostic).strip()


def git(
    repo: Repository,
    environment: Mapping[str, str],
    tools: Tools,
    *arguments: str,
) -> Finished:
    argv = FrozenList(("git", *IDENTITY, *arguments))
    return tools.run(
        Invocation(argv, top(repo), FrozenOrderedDict(environment))
    )


def attempt(
    repo: Repository,
    environment: Mapping[str, str],
    tools: Tools,
    operation: str,
    *arguments: str,
) -> Failure | None:
    done = git(repo, environment, tools, *arguments)
    if done.status == 0:
        return None
    return Failure(f"git {operation}", redacted(done.stderr.decode()))


def has_origin(repo: Repository) -> bool:
    return has_remote(repo, "origin")


def lookup(repo: Repository) -> FrozenList[str] | None:
    return annotated(repo, REF)


def unpushed(repo: Repository) -> FrozenList[str]:
    held = FrozenOrderedSet(annotated(repo, FETCHED) or ())
    return FrozenList(key for key in lookup(repo) or () if key not in held)


def described(repo: Repository, key: str) -> str:
    return ", ".join(repo.lookup_note(key, REF).message.splitlines())


def record(
    repo: Repository, passes: Iterable[tuple[str, str]]
) -> FrozenList[str]:
    return FrozenList(
        key
        for key, message in passes
        if KEY.fullmatch(key) and annotate(repo, REF, key, f"{message}\n")
    )


def probed(
    repo: Repository,
    environment: Mapping[str, str],
    tools: Tools,
    failed: Failure,
) -> Failure | None:
    probe = git(
        repo, environment, tools, "ls-remote", "--exit-code", "origin", REF
    )
    if probe.status == REF_ABSENT:
        return None
    told = (failed.diagnostic, redacted(probe.stderr.decode()))
    return Failure(failed.operation, "\n".join(filter(None, told)))


def fetch(
    repo: Repository,
    environment: Mapping[str, str],
    *,
    absent_ok: bool = False,
    tools: Tools = SUBPROCESSES,
) -> Failure | None:
    if not has_origin(repo):
        return None
    fetching = ("fetch", "fetch", "origin", REFSPEC)
    failed = attempt(repo, environment, tools, *fetching)
    if failed is not None:
        return probed(repo, environment, tools, failed) if absent_ok else failed
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    return attempt(repo, environment, tools, "notes merge", *merge)


def pushed(
    repo: Repository,
    environment: Mapping[str, str],
    tools: Tools,
    attempts: int,
) -> Failure | None:
    failed = attempt(repo, environment, tools, "push", "push", "origin", REF)
    if failed is None:
        return None
    _ = fetch(repo, environment, tools=tools)
    if attempts > 1:
        return pushed(repo, environment, tools, attempts - 1)
    return failed


def push(
    repo: Repository,
    environment: Mapping[str, str],
    attempts: int = PUSH_ATTEMPTS,
    *,
    tools: Tools = SUBPROCESSES,
) -> Failure | None:
    if not has_origin(repo):
        return None
    return pushed(repo, environment, tools, attempts)
