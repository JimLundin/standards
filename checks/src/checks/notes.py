lazy from collections.abc import Sequence

from ordered import FrozenList

from checks.core.values import Outcome
from checks.git import git

REF = "refs/notes/checks"
FETCHED = "refs/notes/origin/checks"
UNION = "cat_sort_uniq"
PUSH_ATTEMPTS = 3


def has_origin(directory: str) -> bool:
    return git(directory, "remote", "get-url", "origin").returncode == 0


def lookup(directory: str) -> FrozenList[str]:
    listed = git(directory, "notes", f"--ref={REF}").stdout
    return FrozenList(
        key for line in listed.splitlines() for _, key, *_ in (line.split(),)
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


def fetch(directory: str) -> bool:
    refspec = f"+{REF}:{FETCHED}"
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    return not has_origin(directory) or (
        git(directory, "fetch", "origin", refspec).returncode == 0
        and git(directory, *merge).returncode == 0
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
            return Outcome(lookup(directory))
        case "record":
            return Outcome(record(directory, rest))
        case "fetch":
            return Outcome(status=0 if fetch(directory) else 1)
        case "push":
            return Outcome(status=0 if push(directory) else 1)
        case _:
            unknown = (
                f"unknown notes command {command}; fix: use `lookup`, `record`,"
                " `fetch` or `push`"
            )
            return Outcome(FrozenList((unknown,)), 2)
