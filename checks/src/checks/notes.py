import re
from dataclasses import dataclass
lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.core.values import Outcome
from checks.git import git
lazy from checks.process import ProcessResult

REF = "refs/notes/checks"
FETCHED = "refs/notes/origin/checks"
UNION = "cat_sort_uniq"
PUSH_ATTEMPTS = 3
REF_ABSENT = 2
USERINFO = re.compile(r"(?<=://)[^/\s]+@")


@dataclass(frozen=True, slots=True)
class Failure:
    operation: str
    command: str
    status: int
    diagnostic: FrozenList[str]


def has_origin(directory: str) -> bool:
    return git(directory, "remote", "get-url", "origin").returncode == 0


def lookup(directory: str, *, strict: bool = False) -> FrozenList[str]:
    listed = git(directory, "notes", f"--ref={REF}")
    if strict:
        listed.check_returncode()
    return FrozenList(
        key
        for line in listed.stdout.splitlines()
        for _, key, *_ in (line.split(),)
    )


def record(directory: str, passes: Sequence[str]) -> FrozenList[str]:
    keys, messages = passes[::2], passes[1::2]
    return FrozenList(
        key
        for key, message in zip(keys, messages, strict=True)
        if git(
            directory, "notes", f"--ref={REF}", "add", "-f", "-m", message, key
        ).returncode
        == 0
    )


def redacted(text: str) -> str:
    return USERINFO.sub("***@", text)


def failures(
    *attempts: tuple[str, Sequence[str], ProcessResult],
) -> FrozenList[Failure]:
    return FrozenList(
        Failure(
            operation,
            redacted(" ".join(("git", *arguments))),
            done.returncode,
            FrozenList(
                redacted(line.rstrip())
                for line in done.stderr.splitlines()
                if line.strip()
            ),
        )
        for operation, arguments, done in attempts
        if done.returncode != 0
    )


def fetch(directory: str, *, absent_ok: bool = False) -> FrozenList[Failure]:
    if not has_origin(directory):
        return FrozenList()
    fetching = ("fetch", "origin", f"+{REF}:{FETCHED}")
    fetched = git(directory, *fetching)
    if fetched.returncode == 0:
        merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
        return failures(("merge", merge, git(directory, *merge)))
    if not absent_ok:
        return failures(("fetch", fetching, fetched))
    probe = ("ls-remote", "--exit-code", "origin", REF)
    probed = git(directory, *probe)
    if probed.returncode == REF_ABSENT:
        return FrozenList()
    return failures(("fetch", fetching, fetched), ("probe", probe, probed))


def reported(found: Sequence[Failure]) -> FrozenList[str]:
    return FrozenList(
        line
        for failure in found
        for line in (
            (
                f"could not fetch recorded passes: the {failure.operation}"
                f" `{failure.command}` exited {failure.status}"
            ),
            *(f"  {line}" for line in failure.diagnostic),
        )
    )


def pushed(directory: str) -> bool:
    landed = git(directory, "push", "origin", REF).returncode == 0
    if not landed:
        _ = fetch(directory)
    return landed


def push(directory: str) -> bool:
    return not has_origin(directory) or any(
        pushed(directory) for _ in range(PUSH_ATTEMPTS)
    )


def run(arguments: Sequence[str], directory: str) -> Outcome:
    command, *rest = arguments
    match command:
        case "lookup":
            return Outcome(
                lookup(directory, strict=tuple(rest) == ("--strict",))
            )
        case "record":
            return Outcome(record(directory, rest))
        case "fetch":
            found = fetch(directory, absent_ok=tuple(rest) == ("--if-present",))
            return Outcome(reported(found), 1 if found else 0)
        case "push":
            return Outcome(status=0 if push(directory) else 1)
        case _:
            unknown = (
                f"unknown notes command {command}; fix: use `lookup`, `record`,"
                " `fetch` or `push`"
            )
            return Outcome(FrozenList((unknown,)), 2)
