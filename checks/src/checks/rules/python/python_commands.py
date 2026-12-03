import re
from pathlib import PurePosixPath
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.base.values import required
lazy from checks.base.git_index import Entry

CONFTEST = "conftest.py"
FULL_PROFILE = re.compile(r'register_profile\(\s*"full"')
IMPORTS = (
    "from importlinter.cli import lint_imports_command\nlint_imports_command()"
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


def import_linter(pins: Mapping[str, str], *, locked: bool) -> FrozenList[str]:
    if locked:
        return FrozenList((
            "uv",
            "run",
            "--frozen",
            "-q",
            "python",
            "-c",
            IMPORTS,
        ))
    return FrozenList((
        "uvx",
        "-q",
        "--from",
        f"import-linter=={required(pins, 'IMPORT_LINTER')}",
        "lint-imports",
    ))
