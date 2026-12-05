lazy from pathlib import Path

from standards_testkit.helpers import gated
from standards_testkit.worktrees import write

from checks.runtime.git import git

CLONE = "".join(
    f"setting_{index} = default_value(parameter_{index}, fallback_{index})\n"
    for index in range(15)
)
BASE = ("commit", "--checks=duplication", "--duplication-base=main")


def committed(project: Path, *arguments: str) -> None:
    done = git(str(project), *arguments)
    assert done.returncode == 0, done.stderr


def test_duplication_checks_the_base_and_keys_passes_to_it(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    write(project, {"first.py": CLONE, "second.py": CLONE})
    committed(project, "init", "-qb", "main")
    committed(project, "add", "-A")
    committed(project, "commit", "-qm", "Base with a clone")

    main = gated("python", project, *BASE)
    assert main.status == 0, main.output
    assert main.outcome("duplication") == ("passed",)

    committed(project, "switch", "-qc", "adds-clone")
    write(project, {"third.py": CLONE})
    committed(project, "add", "third.py")
    committed(project, "commit", "-qm", "Add a clone")

    branch = gated("python", project, *BASE)
    assert branch.status == 1, branch.output
    assert branch.outcome("duplication") == ("failed",)
    assert "third.py" in branch.log("duplication")

    default = gated("python", project, "commit", "--checks=duplication")
    assert default.status == 0, default.output
    assert default.outcome("duplication") == ()

    committed(project, "branch", "-f", "main", "HEAD")
    new_base = gated("python", project, *BASE)
    assert new_base.status == 0, new_base.output
    assert new_base.outcome("duplication") == ("passed",)

    verified = gated("python", project, "--verify", *BASE)
    assert verified.status == 0, verified.output
    assert verified.outcome("duplication") == ("recorded",)

    committed(project, "branch", "-f", "main", "HEAD^")
    earlier_base = gated("python", project, *BASE)
    assert earlier_base.status == 1, earlier_base.output
    assert earlier_base.outcome("duplication") == ("failed",)
