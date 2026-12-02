lazy from collections.abc import Sequence

from ordered import FrozenList

from checks.base.values import Outcome
from checks.runtime.git import git

REF = "refs/notes/checks"
FETCHED = "refs/notes/origin/checks"
UNION = "cat_sort_uniq"
PUSH_ATTEMPTS = 3
REF_ABSENT = 2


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


def fetch(directory: str, *, absent_ok: bool = False) -> bool:
    refspec = f"+{REF}:{FETCHED}"
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    if has_origin(directory):
        if git(directory, "fetch", "origin", refspec).returncode == 0:
            return git(directory, *merge).returncode == 0
        remote = ("ls-remote", "--exit-code", "origin", REF)
        return absent_ok and git(directory, *remote).returncode == REF_ABSENT
    return True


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
            fetched = fetch(
                directory, absent_ok=tuple(rest) == ("--if-present",)
            )
            return Outcome(status=0 if fetched else 1)
        case "push":
            return Outcome(status=0 if push(directory) else 1)
        case _:
            unknown = (
                f"unknown notes command {command}; fix: use `lookup`, `record`,"
                " `fetch` or `push`"
            )
            return Outcome(FrozenList((unknown,)), 2)
