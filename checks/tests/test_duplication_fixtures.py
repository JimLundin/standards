lazy from pathlib import Path

from tests.test_lib import git, outcome, python_run, write

CLONE = "".join(
    f"setting_{index} = default_value(parameter_{index}, fallback_{index})\n"
    for index in range(15)
)
BASE = ("--checks=duplication", "--duplication-base=main")


def test_duplication_checks_the_base_and_keys_passes_to_it(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    write(project, {"first.py": CLONE, "second.py": CLONE})
    _ = git(project, "init", "-qb", "main")
    _ = git(project, "config", "user.name", "fixture")
    _ = git(project, "config", "user.email", "fixture@example.com")
    _ = git(project, "add", "-A")
    _ = git(project, "commit", "-qm", "Base with a clone")

    main = python_run(tmp_path, {}, {}, arguments=("commit", *BASE))
    assert main.status == 0
    assert outcome(main, "duplication") == ("ok Found 1 clones",)

    _ = git(project, "switch", "-qc", "adds-clone")
    write(project, {"third.py": CLONE})
    _ = git(project, "add", "third.py")
    _ = git(project, "commit", "-qm", "Add a clone")

    branch = python_run(tmp_path, {}, {}, arguments=("commit", *BASE))
    assert branch.status == 1
    assert outcome(branch, "duplication") == ("FAIL Found 2 clones (1 new)",)

    default = python_run(
        tmp_path, {}, {}, arguments=("commit", "--checks=duplication")
    )
    assert default.status == 0
    assert outcome(default, "duplication") == ()

    _ = git(project, "branch", "-f", "main", "HEAD")
    new_base = python_run(tmp_path, {}, {}, arguments=("commit", *BASE))
    assert new_base.status == 0
    assert outcome(new_base, "duplication") == ("ok Found 2 clones",)

    verified = python_run(
        tmp_path, {}, {}, arguments=("commit", "--verify", *BASE)
    )
    assert verified.status == 0
    assert outcome(verified, "duplication") == ("ok passed (recorded)",)

    _ = git(project, "branch", "-f", "main", "HEAD^")
    earlier_base = python_run(tmp_path, {}, {}, arguments=("commit", *BASE))
    assert earlier_base.status == 1
    assert outcome(earlier_base, "duplication") == (
        "FAIL Found 2 clones (1 new)",
    )
