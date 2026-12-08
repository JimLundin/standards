import hashlib
lazy from collections.abc import Mapping

import pytest
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import entry, load

from checks.base.git_index import File
from checks.base.values import Finding, Outcome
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


def test_a_script_without_its_bit_and_a_shell_script_are_findings() -> None:
    modes = Modes(
        FrozenList((File("run", "100644 0"), File("build.sh", "100644 1"))),
        FrozenOrderedSet(("run",)),
        FrozenList((File("run", "100755 0"),)),
        FrozenOrderedSet(("run",)),
        FrozenOrderedDict({"run": "#!/usr/bin/python3"}),
    )
    found = checked(modes, load(None))
    unset = (
        "starts with `#!/` but is not executable; fix: run"
        " `git update-index --chmod=+x -- run` from the repository root"
    )
    shell = (
        "is a shell script; fix: rewrite it in Python, or, if it can't apply,"
        " a `shell-script` exception with its reason"
    )
    assert found == Outcome(
        FrozenList((f"run: {unset}", f"build.sh: {shell}", "Found 2 issues")),
        1,
        findings=FrozenList((
            Finding("mode", unset, "run"),
            Finding("shell-script", shell, "build.sh"),
        )),
    )
    excepted = load(entry("run", "mode") + entry("build.sh", "shell-script"))
    assert checked(modes, excepted) == Outcome(
        FrozenList(("All checks passed",))
    )


def yaml_modes(*paths: str) -> Modes:
    files = FrozenList(File(path, "100644 0") for path in paths)
    return Modes(
        files,
        FrozenOrderedSet(),
        files,
        FrozenOrderedSet(),
        FrozenOrderedDict(),
    )


def test_yaml_outside_the_places_only_yaml_is_read_is_a_finding() -> None:
    modes = yaml_modes(
        ".github/workflows/gate.yml",
        "action.yaml",
        "lint/sgconfig.yml",
        "lint/rules/rule.yml",
        "compose.yaml",
    )
    yaml = (
        "is YAML; fix: rewrite it as TOML, or, if its tool reads only YAML, a"
        " `yaml-config` exception with its reason"
    )
    assert checked(modes, load(None)) == Outcome(
        FrozenList((f"compose.yaml: {yaml}", "Found 1 issues")),
        1,
        findings=FrozenList((Finding("yaml-config", yaml, "compose.yaml"),)),
    )
    excepted = load(entry("compose.yaml", "yaml-config"))
    assert checked(modes, excepted) == Outcome(
        FrozenList(("All checks passed",))
    )
    stale = (
        "exceptions.toml (compose.yaml, yaml-config): matches no finding;"
        " fix: remove the entry"
    )
    assert checked(yaml_modes(), excepted).lines == (stale, "Found 1 issues")
