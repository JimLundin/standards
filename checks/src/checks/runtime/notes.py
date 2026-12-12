import re
from typing import Final, final
lazy from collections.abc import Iterable, Mapping

import std.record
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.plan.declaration import Invocation
from checks.runtime.git import (
    IDENTITY,
    SWAP_PATIENCE,
    Notes,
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
RECORDINGS: Final = "refs/notes/librarian-recordings"
RECORDINGS_FETCHED: Final = "refs/notes/origin/librarian-recordings"
RECORDINGS_REFSPEC: Final = f"+{RECORDINGS}:{RECORDINGS_FETCHED}"
ORIGIN_WINS: Final = "theirs"
PUSH_ATTEMPTS: Final = 3
REF_ABSENT: Final = 2
KEY: Final = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
OBJECT_NAME: Final = 40
USERINFO: Final = re.compile(r"(?<=://)[^/\s]+@")


@final
@std.record.record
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


def target(repo: Repository, *, ref: str) -> str | None:
    found = repo.references.get(ref)
    return str(found.target) if found is not None else None


def recordings_unpushed(repo: Repository) -> bool:
    held = target(repo, ref=RECORDINGS)
    return held is not None and held != target(repo, ref=RECORDINGS_FETCHED)


def described(repo: Repository, *, key: str) -> str:
    return ", ".join(repo.lookup_note(key, REF).message.splitlines())


def note_name(key: str) -> str | None:
    return key[:OBJECT_NAME] if KEY.fullmatch(key) else None


def record(
    repo: Repository,
    *,
    message: str,
    passes: Iterable[tuple[str, str]],
    patience: float = SWAP_PATIENCE,
) -> FrozenList[str]:
    texts = FrozenOrderedDict(
        (name, f"{text}\n")
        for key, text in passes
        if (name := note_name(key)) is not None
    )
    notes = Notes(ref=REF, message=f"{message}\n", texts=texts)
    if not texts or not annotate(repo, notes=notes, patience=patience):
        return FrozenList()
    return FrozenList(texts)


def probed(
    repo: Repository,
    *,
    environment: Mapping[str, str],
    tools: Tools,
    failed: Failure,
    ref: str = REF,
) -> Failure | None:
    probe = git(
        repo,
        "ls-remote",
        "--exit-code",
        "origin",
        ref,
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
    merged = attempt(
        repo,
        *merge,
        environment=environment,
        tools=tools,
        operation="notes merge",
    )
    if merged is not None:
        return merged
    return recordings_fetched(repo, environment=environment, tools=tools)


def recordings_fetched(
    repo: Repository, *, environment: Mapping[str, str], tools: Tools
) -> Failure | None:
    failed = attempt(
        repo,
        "fetch",
        "origin",
        RECORDINGS_REFSPEC,
        environment=environment,
        tools=tools,
        operation="fetch",
    )
    if failed is not None:
        return probed(
            repo,
            environment=environment,
            tools=tools,
            failed=failed,
            ref=RECORDINGS,
        )
    merge = (
        "notes",
        f"--ref={RECORDINGS}",
        "merge",
        "-q",
        "-s",
        ORIGIN_WINS,
        RECORDINGS_FETCHED,
    )
    return attempt(
        repo,
        *merge,
        environment=environment,
        tools=tools,
        operation="notes merge",
    )


def shared(repo: Repository) -> FrozenList[str]:
    return FrozenList(
        ref for ref in (REF, RECORDINGS) if target(repo, ref=ref) is not None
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
        *shared(repo),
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
    if not has_origin(repo) or not shared(repo):
        return None
    return pushed(repo, environment=environment, tools=tools, attempts=attempts)
