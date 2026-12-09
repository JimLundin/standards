from typing import Final

from ordered.types import FrozenList
from standards_testkit.helpers import entry, load

from checks.base.values import Finding as Reported
from checks.rules.repository.shell import (
    Failure,
    Function,
    Role,
    manifest_run,
    manifest_share_run,
    passing,
    shell_files,
)
from tests.texts import exclusions

MOVE: Final = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)


def test_shell_exclusions_are_read_from_the_shell_files() -> None:
    assert exclusions(None) == FrozenList()
    assert exclusions("[]") == FrozenList()
    assert exclusions('["src/main.rs", "src/io.rs"]') == FrozenList((
        "src/main.rs",
        "src/io.rs",
    ))
    assert exclusions("{") is None
    assert exclusions('{"a": 1}') is None


def at(path: str, decisions: int, *, in_shell: bool = True) -> Function:
    return Function(path, 1, "f", decisions, in_shell, Role.SHELL_FUNCTION)


def test_a_manifest_run_names_its_findings_and_stale_file_exceptions() -> None:
    excepted = load(
        entry("src/live.rs", "shell")
        + entry("src/gone.rs", "shell")
        + entry("src/other.rs", "api")
        + entry("Cargo.toml", "shell")
    )
    items = (at("src/live.rs", 3), at("src/hot.rs", 3), at("src/gone.rs", 1))
    hot, stale = manifest_run(items, excepted, "Cargo.toml").findings
    assert hot == Reported(
        "shell",
        f"the shell function `f` makes 3 decisions (limit 2){MOVE}",
        "src/hot.rs",
        1,
    )
    assert stale == Reported(
        "stale-exception",
        "(src/gone.rs, shell) matches no finding; fix: remove the entry",
        "exceptions.toml",
    )


def test_a_manifest_share_run_reports_only_its_manifest_exception_stale() -> (
    None
):
    excepted = load(
        entry("src/gone.rs", "shell") + entry("Cargo.toml", "shell")
    )
    items = (at("src/gone.rs", 1), at("src/lib.rs", 30, in_shell=False))
    result = manifest_share_run(items, excepted, "Cargo.toml")
    assert tuple(found.message for found in result.findings) == (
        "(Cargo.toml, shell) matches no finding; fix: remove the entry",
    )


UNMEASURED: Final = (
    "cannot be measured: no parse; fix: fix the syntax, or, if it can't"
    " apply, a `shell` exception with its reason"
)


def spread(shell: int, core: int) -> FrozenList[Function]:
    return FrozenList((
        *(at(f"src/s{n}.rs", 2) for n in range(shell)),
        *(at(f"src/c{n}.rs", 2, in_shell=False) for n in range(core)),
    ))


def test_a_function_at_the_limit_passes() -> None:
    items = (at("src/a.rs", 2),)
    assert not manifest_run(items, load(None), "Cargo.toml").findings


def test_an_unmeasured_file_is_reported_unless_excepted() -> None:
    items = (
        Failure("src/a.rs", "no parse", "fix the syntax"),
        Failure("src/b.rs", "no parse", "fix the syntax"),
    )
    excepted = load(entry("src/b.rs", "shell"))
    assert manifest_run(items, excepted, "Cargo.toml").findings == (
        Reported("shell", UNMEASURED, "src/a.rs"),
    )


def test_an_unmeasured_file_leaves_its_exceptions_undecided() -> None:
    items = (
        Failure("src/b.rs", "no parse", "fix the syntax"),
        at("src/a.rs", 1),
    )
    excepted = load(entry("src/b.rs", "shell"))
    assert not manifest_run(items, excepted, "Cargo.toml").findings


def test_a_shell_from_a_quarter_of_twenty_decisions_is_reported() -> None:
    result = manifest_share_run(spread(5, 5), load(None), "Cargo.toml")
    assert result.findings == (
        Reported(
            "shell-share",
            f"the shell makes 10 of 20 decisions (limit 25%){MOVE}",
            "Cargo.toml",
        ),
    )
    quarter = (
        *spread(2, 7),
        at("src/s9.rs", 1),
        at("src/c9.rs", 1, in_shell=False),
    )
    assert not manifest_share_run(quarter, load(None), "Cargo.toml").findings


def test_an_excepted_shell_share_is_neither_reported_nor_stale() -> None:
    excepted = load(entry("Cargo.toml", "shell") + entry("src/s0.rs", "shell"))
    items = (*spread(5, 5), at("src/s0.rs", 3))
    assert not manifest_share_run(items, excepted, "Cargo.toml").findings
    assert not manifest_run(items, excepted, "Cargo.toml").findings


def test_passing_names_the_shell_share() -> None:
    assert passing(spread(0, 2)) == "no shell"
    assert passing(spread(1, 2)) == "shell makes 2 of 6 decisions"


def test_shell_files_hold_only_shell_functions() -> None:
    items = (
        at("src/a.rs", 1),
        at("src/a.rs", 1),
        at("src/b.rs", 1),
        at("src/b.rs", 1, in_shell=False),
        at("src/c.rs", 1, in_shell=False),
    )
    assert shell_files(items) == ("src/a.rs",)


def test_a_passing_run_names_the_shell_share() -> None:
    items = spread(1, 3)
    assert manifest_run(items, load(None), "Cargo.toml").lines == (
        "shell makes 2 of 8 decisions",
    )
    assert manifest_share_run(items, load(None), "Cargo.toml").lines == (
        "shell makes 2 of 8 decisions",
    )
