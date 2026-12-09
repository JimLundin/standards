import hashlib
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from shlex import quote
from typing import Final, final
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import MODE, SHELL_SCRIPT, YAML_CONFIG
from checks.base.stale import Finding, reported, stale_exceptions
from checks.base.values import Finding as Reported
lazy from checks.base.exceptions import Exceptions, Issue
lazy from checks.base.git_index import File
lazy from checks.base.values import Outcome


@final
@dataclass(frozen=True, slots=True)
class Modes:
    index: FrozenList[File]
    scripts: FrozenOrderedSet[str]
    worktree: FrozenList[File]
    worktree_scripts: FrozenOrderedSet[str]
    shebangs: FrozenOrderedDict[str, str]


SHELL_SUFFIXES: Final = FrozenOrderedSet((
    ".sh",
    ".bash",
    ".zsh",
    ".ksh",
    ".fish",
))
SHELLS: Final = FrozenOrderedSet((
    "sh",
    "bash",
    "zsh",
    "dash",
    "ksh",
    "ash",
    "fish",
))


def mode_version(index: bytes, worktree: bytes, exceptions: str | None) -> str:
    digests = (hashlib.sha256(index), hashlib.sha256(worktree))
    found = ":".join(digest.hexdigest() for digest in digests)
    return f"{found}:{exceptions or 'missing'}"


def violations(
    files: Sequence[File], scripts: FrozenOrderedSet[str]
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        file.path
        for file in files
        if file.mode == "100644" and file.path in scripts
    )


def advice(path: str, *, in_index: bool, in_worktree: bool) -> str:
    commands = (
        ("chmod +x", in_worktree),
        ("git update-index --chmod=+x", in_index),
    )
    fix = " and ".join(
        f"`{command} -- {quote(path)}`"
        for command, needed in commands
        if needed
    )
    return f"starts with `#!/` but is not executable; fix: run {fix} from the repository root"


def runs_in_shell(shebang: str) -> bool:
    names = (
        PurePosixPath(word).name for word in shebang.removeprefix("#!").split()
    )
    interpreter = FrozenList(
        name for name in names if name != "env" and not name.startswith("-")
    )[:1]
    return any(name in SHELLS for name in interpreter)


def shell_scripts(
    files: Sequence[File], shebangs: FrozenOrderedDict[str, str]
) -> FrozenOrderedSet[str]:
    shebanged = FrozenOrderedSet(
        path for path, shebang in shebangs.items() if runs_in_shell(shebang)
    )
    return FrozenOrderedSet(
        file.path
        for file in files
        if PurePosixPath(file.path).suffix in SHELL_SUFFIXES
        or file.path in shebanged
    )


SHELL_ADVICE: Final = (
    "is a shell script; fix: rewrite it in Python, or, if it can't apply, a"
    f" `{SHELL_SCRIPT}` exception with its reason"
)


YAML_SUFFIXES: Final = FrozenOrderedSet((".yml", ".yaml"))
GITHUB_YAML: Final = FrozenList((
    ".github/workflows/*",
    ".github/actions/*/action.yml",
    ".github/actions/*/action.yaml",
    "action.yml",
    "action.yaml",
))
AST_GREP_CONFIGS: Final = FrozenOrderedSet(("sgconfig.yml", "sgconfig.yaml"))
YAML_ADVICE: Final = (
    "is YAML; fix: rewrite it as TOML, or, if its tool reads only YAML, a"
    f" `{YAML_CONFIG}` exception with its reason"
)


def yaml_files(files: Sequence[File]) -> FrozenOrderedSet[str]:
    paths = FrozenList(PurePosixPath(file.path) for file in files)
    ast_grep = FrozenOrderedSet(
        path.parent for path in paths if path.name in AST_GREP_CONFIGS
    )
    return FrozenOrderedSet(
        path.as_posix()
        for path in paths
        if path.suffix in YAML_SUFFIXES
        and not any(fnmatchcase(path.as_posix(), glob) for glob in GITHUB_YAML)
        and ast_grep.isdisjoint(path.parents)
    )


def stale(
    exceptions: Exceptions, rule: str, paths: FrozenOrderedSet[str]
) -> FrozenList[Issue]:
    return stale_exceptions(
        exceptions.entries,
        FrozenList(Finding(path, rule) for path in paths),
        rule=rule,
    )


def checked(modes: Modes, exceptions: Exceptions) -> Outcome:
    tracked = FrozenOrderedSet(file.path for file in modes.index)
    staged = violations(modes.index, modes.scripts)
    unstaged = violations(modes.worktree, modes.worktree_scripts) & tracked
    shells = shell_scripts(modes.index, modes.shebangs)
    yamls = yaml_files(modes.index)
    return reported(
        FrozenList((
            *(
                Reported(
                    MODE,
                    advice(
                        path,
                        in_index=path in staged,
                        in_worktree=path in unstaged,
                    ),
                    path,
                )
                for path in staged | unstaged
                if not exceptions.covers(MODE, path)
            ),
            *(
                Reported(SHELL_SCRIPT, SHELL_ADVICE, path)
                for path in shells
                if not exceptions.covers(SHELL_SCRIPT, path)
            ),
            *(
                Reported(YAML_CONFIG, YAML_ADVICE, path)
                for path in yamls
                if not exceptions.covers(YAML_CONFIG, path)
            ),
        )),
        stale(exceptions, MODE, staged | unstaged)
        + stale(exceptions, SHELL_SCRIPT, shells)
        + stale(exceptions, YAML_CONFIG, yamls),
    )
