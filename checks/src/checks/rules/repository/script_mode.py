from dataclasses import dataclass
from shlex import quote
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedSet

from checks.base.exceptions import EXCEPTIONS, MODE, exceptions_in
from checks.base.git_index import File, listing
from checks.base.stale import Finding, stale_issues
from checks.base.values import Inputs, Outcome, Request, summarized, text
lazy from checks.base.exceptions import Exceptions


def request(arguments: Sequence[str], _: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS, *arguments)))


def shebangs(source: str) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        path
        for path, _, line in (
            record.rpartition("\0") for record in source.split("\0#!/\n")
        )
        if line == "1"
    )


@dataclass(frozen=True, slots=True)
class Modes:
    index: FrozenList[File]
    scripts: FrozenOrderedSet[str]
    worktree: FrozenList[File]
    worktree_scripts: FrozenOrderedSet[str]


def violations(
    files: Sequence[File], scripts: FrozenOrderedSet[str]
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        file.path
        for file in files
        if file.mode == "100644" and file.path in scripts
    )


def finding(path: str, *, in_index: bool, in_worktree: bool) -> str:
    commands = (
        ("chmod +x", in_worktree),
        ("git update-index --chmod=+x", in_index),
    )
    fix = " and ".join(
        f"`{command} -- {quote(path)}`"
        for command, needed in commands
        if needed
    )
    return f"{path}: starts with `#!/` but is not executable; fix: run {fix} from the repository root"


def checked(modes: Modes, exceptions: Exceptions) -> Outcome:
    tracked = FrozenOrderedSet(file.path for file in modes.index)
    staged = violations(modes.index, modes.scripts)
    unstaged = violations(modes.worktree, modes.worktree_scripts) & tracked
    stale = stale_issues(
        FrozenList(entry for entry in exceptions.entries if entry.rule == MODE),
        FrozenList(Finding(path, MODE) for path in staged | unstaged),
    )
    return summarized(
        FrozenList(
            finding(path, in_index=path in staged, in_worktree=path in unstaged)
            for path in staged | unstaged
            if not exceptions.covers(MODE, path)
        )
        + FrozenList(f"{issue.path}: {issue.message}" for issue in stale)
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    index, index_matches, worktree, worktree_matches = arguments
    return checked(
        Modes(
            listing(text(inputs.texts, index)),
            shebangs(text(inputs.texts, index_matches)),
            listing(text(inputs.texts, worktree)),
            shebangs(text(inputs.texts, worktree_matches)),
        ),
        exceptions_in(inputs),
    )
