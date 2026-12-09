from typing import Final
lazy from collections.abc import Mapping

from checks.rules.repository.shell import functions
from standards_testkit.helpers import entry, load
lazy from ordered.types import FrozenList

from standards_python.rules.shell import PYTHON_MEASURE
from tests.texts import python_records, python_run, python_share_run

LAYERED: Final = """\
[[tool.importlinter.contracts]]
type = "layers"
containers = ["app"]
layers = ["shell", "core"]
"""


THIN: Final = "def run(a):\n    return a or 1\n"


def python_outcome(
    sources: Mapping[str, str],
    *,
    pyproject: str | None = LAYERED,
    exceptions: str | None = None,
) -> tuple[FrozenList[str], int]:
    result = python_run(pyproject, sources, load(exceptions))
    return result.lines, result.status


def python_shared(
    sources: Mapping[str, str],
    *,
    pyproject: str | None = LAYERED,
    exceptions: str | None = None,
) -> tuple[FrozenList[str], int]:
    result = python_share_run(pyproject, sources, load(exceptions))
    return result.lines, result.status


def test_python_modules_outside_the_bottom_layer_are_the_shell() -> None:
    items = functions(
        python_records(
            LAYERED,
            {
                "src/app/shell/cli.py": THIN,
                "src/app/core/model.py": THIN,
                "src/app/__main__.py": THIN,
            },
        )
    )
    assert [(item.path, item.in_shell) for item in items] == [
        ("src/app/shell/cli.py", True),
        ("src/app/core/model.py", False),
        ("src/app/__main__.py", True),
    ]


def test_a_python_file_that_does_not_parse_names_the_python_fix() -> None:
    (unmeasured, _), status = python_outcome({
        "src/app/shell/cli.py": "def f(:\n"
    })
    assert status == 1
    assert unmeasured.startswith(
        f"src/app/shell/cli.py: cannot be measured: invalid syntax (line 1); fix: {PYTHON_MEASURE}"
    )


MOVE: Final = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)


THICK: Final = "def run(a, b, c):\n    if a:\n        pass\n    if b:\n        pass\n    return c or a\n"


def test_a_python_project_without_a_layers_contract_has_no_shell() -> None:
    sources = {"src/app/cli.py": THICK * 9}
    assert python_outcome(sources, pyproject=None) == (("no shell",), 0)
    assert python_shared(sources, pyproject="[project]\n") == (("no shell",), 0)


def test_a_thick_python_shell_function_fails_unless_its_file_is_excepted() -> (
    None
):
    sources = {"src/app/shell/cli.py": THICK, "src/app/core/model.py": THICK}
    assert python_outcome(sources) == (
        (
            f"src/app/shell/cli.py:1: the shell function `run` makes 3 decisions (limit 2){MOVE}",
            "Found 1 issues",
        ),
        1,
    )
    assert python_outcome(
        sources, exceptions=entry("src/app/shell/cli.py", "shell")
    ) == (("shell makes 3 of 6 decisions",), 0)
    lines, status = python_outcome(
        sources, exceptions=entry("src/app/core/model.py", "shell")
    )
    _, stale, _ = lines
    assert status == 1
    assert stale.startswith(
        "exceptions.toml (src/app/core/model.py, shell): matches no finding"
    )


def test_the_python_share_is_judged_on_pyproject_toml() -> None:
    sources = {
        "src/app/shell/cli.py": THIN * 6,
        "src/app/core/model.py": THICK * 5,
    }
    assert python_shared(sources) == (
        (
            f"pyproject.toml: the shell makes 6 of 21 decisions (limit 25%){MOVE}",
            "Found 1 issues",
        ),
        1,
    )
    assert python_shared(
        sources, exceptions=entry("pyproject.toml", "shell")
    ) == (("shell makes 6 of 21 decisions",), 0)
    _, status = python_shared({**sources, "src/app/core/more.py": THICK})
    assert status == 0
