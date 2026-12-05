import hashlib
lazy from collections.abc import Mapping

import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import entry, load

from checks.base.git_index import File
from checks.rules.repository.script_mode import Modes, checked, mode_version


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("exceptions", "named"), [("abc123", "abc123"), (None, "missing")]
)
def test_a_mode_version_digests_the_index_and_worktree_and_names_exceptions(
    exceptions: str | None, named: str
) -> None:
    found = mode_version(b"index", b"worktree", exceptions)
    assert found == f"{digest(b'index')}:{digest(b'worktree')}:{named}"


def shells(shebangs: Mapping[str, str]) -> FrozenList[tuple[str, str, str]]:
    files = FrozenList(File(path, "100755 0") for path in shebangs)
    modes = Modes(
        files,
        FrozenOrderedSet(shebangs),
        files,
        FrozenOrderedSet(shebangs),
        FrozenOrderedDict(shebangs),
    )
    *found, _ = checked(modes, load(None)).lines
    return FrozenList(line.partition(":") for line in found)


def test_a_shell_script_is_named_by_the_first_word_its_shebang_runs() -> None:
    found = shells({
        "spaced": "#! /bin/sh",
        "env": "#!/usr/bin/env -S bash -eu",
        "python": "#!/usr/bin/env python3 sh",
        "bare": "#!",
    })
    assert tuple(path for path, _, _ in found) == ("spaced", "env")


def test_a_mode_exception_for_an_executable_script_is_stale() -> None:
    files = FrozenList((File("run", "100755 0"),))
    modes = Modes(
        files,
        FrozenOrderedSet(("run",)),
        files,
        FrozenOrderedSet(("run",)),
        FrozenOrderedDict({"run": "#!/usr/bin/python3"}),
    )
    found = checked(modes, load(entry("run", "mode")))
    assert found.lines == (
        "exceptions.toml (run, mode): matches no finding; fix: remove the entry",
        "Found 1 issues",
    )
