from re import compile as regex
from typing import Final, final
lazy from collections.abc import Iterable, Mapping

from standards_runtime import records
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)

from checks.plan.declaration import Invocation
from checks.runtime.git import (
    IDENTITY,
    SWAP_PATIENCE,
    annotate,
    annotated,
    has_remote,
    top,
)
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
@records.record
class Failure:
    operation: str
    diagnostic: str


def redacted(diagnostic: str) -> str:
    return USERINFO.sub("***@", diagnostic).strip()


def git(
    repo: Repository,
    *arguments: str,
    environment: Mapping[str, str],
    tools: Tools,
) -> Finished:
    argv = FrozenList(("git", *IDENTITY, *arguments))
    return tools.run(
        Invocation(argv=argv, cwd=top(repo), env=FrozenOrderedDict(environment))
    )


def attempt(
    repo: Repository,
    *arguments: str,
    environment: Mapping[str, str],
    tools: Tools,
    operation: str,
) -> Failure | None:
    done = git(repo, *arguments, environment=environment, tools=tools)
    if done.status == 0:
        return None
    return Failure(
        operation=f"git {operation}", diagnostic=redacted(done.stderr.decode())
    )


def has_origin(repo: Repository) -> bool:
    return has_remote(repo, name="origin")


def lookup(repo: Repository) -> FrozenList[str] | None:
    return annotated(repo, ref=REF)


def unpushed(repo: Repository) -> FrozenList[str]:
    held = FrozenOrderedSet(annotated(repo, ref=FETCHED) or ())
    return FrozenList(key for key in lookup(repo) or () if key not in held)


def described(repo: Repository, *, key: str) -> str:
    return ", ".join(repo.lookup_note(key, REF).message.splitlines())


def record(
    repo: Repository,
    *,
    passes: Iterable[tuple[str, str]],
    patience: float = SWAP_PATIENCE,
) -> FrozenList[str]:
    return FrozenList(
        key
        for key, message in passes
        if KEY.fullmatch(key)
        and annotate(
            repo, ref=REF, key=key, message=f"{message}\n", patience=patience
        )
    )


def probed(
    repo: Repository,
    *,
    environment: Mapping[str, str],
    tools: Tools,
    failed: Failure,
) -> Failure | None:
    probe = git(
        repo,
        "ls-remote",
        "--exit-code",
        "origin",
        REF,
        environment=environment,
        tools=tools,
    )
    if probe.status == REF_ABSENT:
        return None
    told = (failed.diagnostic, redacted(probe.stderr.decode()))
    return Failure(
        operation=failed.operation, diagnostic="\n".join(filter(None, told))
    )


def fetch(
    repo: Repository,
    *,
    environment: Mapping[str, str],
    absent_ok: bool = False,
    tools: Tools = SUBPROCESSES,
) -> Failure | None:
    if not has_origin(repo):
        return None
    failed = attempt(
        repo,
        "fetch",
        "origin",
        REFSPEC,
        environment=environment,
        tools=tools,
        operation="fetch",
    )

    if failed is not None:
        return (
            probed(repo, environment=environment, tools=tools, failed=failed)
            if absent_ok
            else failed
        )
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    return attempt(
        repo,
        *merge,
        environment=environment,
        tools=tools,
        operation="notes merge",
    )


def pushed(
    repo: Repository,
    *,
    environment: Mapping[str, str],
    tools: Tools,
    attempts: int,
) -> Failure | None:
    failed = attempt(
        repo,
        "push",
        "origin",
        REF,
        environment=environment,
        tools=tools,
        operation="push",
    )
    if failed is None:
        return None
    _ = fetch(repo, environment=environment, tools=tools)
    if attempts > 1:
        return pushed(
            repo, environment=environment, tools=tools, attempts=attempts - 1
        )
    return failed


def push(
    repo: Repository,
    *,
    environment: Mapping[str, str],
    attempts: int = PUSH_ATTEMPTS,
    tools: Tools = SUBPROCESSES,
) -> Failure | None:
    if not has_origin(repo):
        return None
    return pushed(repo, environment=environment, tools=tools, attempts=attempts)
