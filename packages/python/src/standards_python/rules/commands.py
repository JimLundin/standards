import re
from glob import escape
from pathlib import PurePosixPath
from typing import Final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList
lazy from checks.base.git_index import Entry
lazy from checks.base.pins import Pins

from standards_python.rules.mutmut import mutant_patterns

CONFTEST: Final = "conftest.py"
FULL_PROFILE: Final = re.compile(r'register_profile\(\s*"full"')
IMPORTS: Final = (
    "from importlinter.cli import lint_imports_command\nlint_imports_command()"
)
UV_RUN: Final = FrozenList(("uv", "run", "--frozen", "-q"))
MUTMUT_SHELL: Final = (
    "import sys; from mutmut.configuration import config;"
    " given = sys.argv[1:]; split = given.index('--');"
    " config().do_not_mutate.extend(given[:split]);"
    " from mutmut.__main__ import cli; cli(['run', *given[split + 1:]])"
)


def conftests(entries: Sequence[Entry]) -> FrozenList[str]:
    return FrozenList(
        entry.path
        for entry in entries
        if PurePosixPath(entry.path).name == CONFTEST
    )


def release_arguments(conftests: Sequence[str]) -> FrozenList[str]:
    profiled = any(
        FULL_PROFILE.search(line)
        for text in conftests
        for line in text.splitlines()
    )
    return FrozenList((
        "-m",
        "",
        *(("--hypothesis-profile=full",) if profiled else ()),
    ))


def import_linter(pins: Pins, *, locked: bool) -> FrozenList[str]:
    if locked:
        return FrozenList((*UV_RUN, "python", "-c", IMPORTS))
    return FrozenList((
        "uvx",
        "-q",
        "--from",
        f"import-linter=={pins.IMPORT_LINTER}",
        "lint-imports",
    ))


def mutmut_run(
    shell: Sequence[str], *, modules: Sequence[str], jobs: int
) -> FrozenList[str]:
    names = ("--max-children", str(jobs), *mutant_patterns(modules))
    if not shell:
        return FrozenList((*UV_RUN, "mutmut", "run", *names))
    patterns = FrozenList(map(escape, shell))
    return FrozenList((
        *UV_RUN,
        "python",
        "-c",
        MUTMUT_SHELL,
        *patterns,
        "--",
        *names,
    ))
