lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.base.values import Outcome
from checks.rules.repository.queue import (
    MAIN,
    comment,
    deletion,
    dispatch,
    dropped,
    fetched,
    landed,
    merged,
    merging,
    regated,
    settling,
    tracked,
)
from checks.runtime.git import git
from checks.runtime.process import run

HERE = "."


def succeeded(*arguments: str) -> bool:
    return not git(HERE, *arguments).returncode


def contains_main(revision: str) -> bool:
    return succeeded("merge-base", "--is-ancestor", MAIN, revision)


def failed(line: str) -> Outcome:
    return Outcome(FrozenList((line,)), 1)


def merge_main(branch: str) -> Outcome:
    steps = merging(branch)
    refused = next((why for step, why in steps if not succeeded(*step)), None)
    if refused is not None:
        return failed(refused)
    return Outcome(FrozenList((merged(git(HERE, "rev-parse", "HEAD").stdout),)))


def done(line: str, *commands: Sequence[str]) -> Outcome:
    errors = FrozenList(
        ran.stderr.strip()
        for command in commands
        for ran in (run(*command),)
        if ran.returncode
    )
    return Outcome(FrozenList((line, *errors)), 1 if errors else 0)


def settle(repository: str, branch: str, url: str, *, passed: bool) -> Outcome:
    _ = git(HERE, "fetch", "origin", *fetched(branch))
    current = contains_main(tracked(branch))
    match settling(passed=passed, current=current):
        case "drop":
            _ = run(*comment(repository, branch, url))
            return done(dropped(branch, url), deletion(branch))
        case "land" if succeeded(
            "push", "origin", f"{tracked(branch)}:refs/heads/main"
        ):
            return done(
                landed(branch),
                deletion(branch),
                dispatch(repository, "standards.yml", "main"),
            )
        case _:
            return done(
                regated(branch), dispatch(repository, "queued.yml", branch)
            )
