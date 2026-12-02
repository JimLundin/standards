import re
from dataclasses import dataclass, field
lazy from collections.abc import Iterable, Sequence

from ordered import FrozenList

from checks.base.values import Outcome
from checks.runtime.git import (
    annotate,
    annotated,
    git,
    has_remote,
    repository,
    top,
)
lazy from checks.runtime.git import Repository

REF = "refs/notes/checks"
FETCHED = "refs/notes/origin/checks"
REFSPEC = f"+{REF}:{FETCHED}"
UNION = "cat_sort_uniq"
PUSH_ATTEMPTS = 3
REF_ABSENT = 2
KEY = re.compile(r"[0-9a-fA-F]{40}")
USERINFO = re.compile(r"(?<=://)[^/\s@]+@")


@dataclass(frozen=True, slots=True)
class Failure:
    operation: str
    diagnostic: str


@dataclass(frozen=True, slots=True)
class Reply:
    outcome: Outcome = field(default_factory=Outcome)
    diagnostic: str = ""


def redacted(diagnostic: str) -> str:
    return USERINFO.sub("", diagnostic).strip()


def attempt(
    repo: Repository, operation: str, *arguments: str
) -> Failure | None:
    done = git(top(repo), *arguments)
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


def absent(repo: Repository) -> bool:
    probe = git(top(repo), "ls-remote", "--exit-code", "origin", REF)
    return probe.returncode == REF_ABSENT


def fetch(repo: Repository, *, absent_ok: bool = False) -> Failure | None:
    if not has_origin(repo):
        return None
    failed = attempt(repo, "fetch", "fetch", "origin", REFSPEC)
    if failed is None:
        merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
        return attempt(repo, "notes merge", *merge)
    return None if absent_ok and absent(repo) else failed


def push(repo: Repository, attempts: int = PUSH_ATTEMPTS) -> Failure | None:
    if not has_origin(repo):
        return None
    failed = attempt(repo, "push", "push", "origin", REF)
    if failed is None:
        return None
    _ = fetch(repo)
    return push(repo, attempts - 1) if attempts > 1 else failed


def looked_up(repo: Repository | None, *, strict: bool) -> Reply:
    keys = lookup(repo) if repo else None
    if keys is None:
        return Reply(Outcome(status=1 if strict else 0))
    return Reply(Outcome(keys))


def fetched(repo: Repository, *, absent_ok: bool) -> Reply:
    failed = fetch(repo, absent_ok=absent_ok)
    if failed is None:
        return Reply()
    told = f"{failed.operation} failed: {failed.diagnostic}\n"
    return Reply(Outcome(status=1), told if absent_ok else "")


def run(arguments: Sequence[str], directory: str) -> Reply:
    command, *rest = arguments
    repo = repository(directory)
    match command:
        case "lookup":
            return looked_up(repo, strict=tuple(rest) == ("--strict",))
        case "record":
            passes = zip(rest[::2], rest[1::2], strict=True)
            kept = record(repo, passes) if repo else FrozenList[str]()
            return Reply(Outcome(kept))
        case "fetch":
            if_present = tuple(rest) == ("--if-present",)
            return fetched(repo, absent_ok=if_present) if repo else Reply()
        case "push":
            return Reply(Outcome(status=1 if repo and push(repo) else 0))
        case _:
            unknown = (
                f"unknown notes command {command}; fix: use `lookup`, `record`,"
                " `fetch` or `push`"
            )
            return Reply(Outcome(FrozenList((unknown,)), 2))
