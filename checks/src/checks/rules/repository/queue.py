from typing import Literal

from ordered.types import FrozenList

MAIN = "origin/main"
QUEUE = "queue/"

type Settling = Literal["land", "regate", "drop"]


def settling(*, passed: bool, current: bool) -> Settling:
    if not passed:
        return "drop"
    return "land" if current else "regate"


def name_of(branch: str) -> str:
    return branch.removeprefix(QUEUE)


def tracked(branch: str) -> str:
    return f"origin/{branch}"


def fetched(branch: str) -> FrozenList[str]:
    return FrozenList(
        f"+refs/heads/{name}:refs/remotes/origin/{name}"
        for name in ("main", branch)
    )


def merging(branch: str) -> FrozenList[tuple[FrozenList[str], str]]:
    return FrozenList((
        (
            FrozenList(("merge", "--no-ff", "--no-edit", MAIN)),
            conflicted(branch),
        ),
        (
            FrozenList(("push", "origin", f"HEAD:refs/heads/{branch}")),
            rejected(branch),
        ),
    ))


def merged(commit: str) -> str:
    return f"commit={commit.strip()}"


def conflicted(branch: str) -> str:
    return (
        f"::error::{branch} conflicts with main;"
        f" fix: merge main into {name_of(branch)} and push it to {branch} again"
    )


def rejected(branch: str) -> str:
    return (
        f"::error::pushing the merge of main into {branch} failed, as it does"
        " when main changed a workflow file;"
        f" fix: merge main into {name_of(branch)} and push it to {branch} again"
    )


def landed(branch: str) -> str:
    return f"Landed {branch} on main."


def regated(branch: str) -> str:
    return f"main moved since {branch} was gated; the queue gates it again."


def dropped(branch: str, url: str) -> str:
    return (
        f"The queue failed to land {branch} and deleted it; main is unchanged."
        f" See {url}."
    )


def deletion(branch: str) -> FrozenList[str]:
    return FrozenList(("git", "push", "origin", "--delete", branch))


def dispatch(repository: str, workflow: str, ref: str) -> FrozenList[str]:
    return FrozenList((
        "gh",
        "workflow",
        "run",
        workflow,
        "--repo",
        repository,
        "--ref",
        ref,
    ))


def comment(repository: str, branch: str, url: str) -> FrozenList[str]:
    return FrozenList((
        "gh",
        "pr",
        "comment",
        name_of(branch),
        "--repo",
        repository,
        "--body",
        dropped(branch, url),
    ))
