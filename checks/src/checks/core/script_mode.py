from shlex import quote
lazy from collections.abc import Sequence

from ordered import FrozenList, FrozenOrderedSet

from checks.core.exceptions import EXCEPTIONS, MODE, exceptions_in
from checks.core.git_index import File, listing
from checks.core.values import Inputs, Outcome, Request, summarized, text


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


def violations(files: Sequence[File], matches: str) -> FrozenOrderedSet[str]:
    scripts = shebangs(matches)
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


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    index, index_matches, worktree, worktree_matches = arguments
    files = listing(text(inputs.texts, index))
    tracked = FrozenOrderedSet(file.path for file in files)
    staged = violations(files, text(inputs.texts, index_matches))
    worktree_files = listing(text(inputs.texts, worktree))
    unstaged = (
        violations(worktree_files, text(inputs.texts, worktree_matches))
        & tracked
    )
    exceptions = exceptions_in(inputs)
    return summarized(
        FrozenList(
            finding(path, in_index=path in staged, in_worktree=path in unstaged)
            for path in staged | unstaged
            if not exceptions.covers(MODE, path)
        )
    )
