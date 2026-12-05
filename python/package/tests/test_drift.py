from dataclasses import replace
from functools import partial
from itertools import starmap
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.exceptions import Issue
from checks.base.schema import InvalidInputError, Records, Wanted
from checks.rules.repository.drift import Snapshot
from ordered.types import FrozenList, FrozenOrderedDict
from standards_python.rules.drift import (
    hypothesis_profiles,
    python_drift,
    python_wanted,
)
from standards_testkit.helpers import assert_each_names_the_fix

from tests.texts import staged


def wanted_of(bare: Snapshot, records: Records) -> FrozenList[Wanted]:
    held = replace(bare, records=records)
    return FrozenList(
        each
        for want in (python_wanted,)
        for each in want(held)
    )


def snapshot(
    project: Mapping[str, str],
    standards: Mapping[str, str],
    files: Sequence[str] = (),
    resolved: Mapping[str, str] | None = None,
) -> Snapshot:
    bare = Snapshot(
        FrozenList(files or tuple(project)),
        FrozenOrderedDict(project),
        FrozenOrderedDict(standards),
        FrozenOrderedDict(resolved or {}),
    )
    return replace(bare, records=staged(partial(wanted_of, bare)))


def issues(*entries: tuple[str, str, str]) -> FrozenList[Issue]:
    found = FrozenList(
        Issue(
            path,
            (
                f"{problem}, or, if it can't apply, a `drift:{key}` exception"
                " with its reason"
            ),
            f"drift:{key}",
        )
        for path, key, problem in entries
    )
    assert_each_names_the_fix(found)
    return found


def refused(*entries: tuple[str, str]) -> FrozenList[Issue]:
    found = FrozenList(starmap(Issue, entries))
    assert_each_names_the_fix(found)
    return found


STANDARD_PYPROJECT = """
[tool.ruff]
preview = true
[tool.ruff.lint]
select = ["ALL"]
ignore = ["D"]
[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"os.environ".msg = "x"
"sys.argv".msg = "y"
[tool.basedpyright]
typeCheckingMode = "all"
reportAny = "error"
[tool.pytest]
addopts = ["--a", "--b"]
[tool.mutmut]
pytest_add_cli_args = ["--m"]
[[tool.importlinter.contracts]]
type = "layers"
exhaustive = true
"""


STANDARD_CONFTEST = """
from hypothesis import settings
settings.register_profile("fast", max_examples=10)
settings.register_profile("full", max_examples=1000)
"""


PYTHON_STANDARDS = FrozenOrderedDict({
    "python/pyproject.toml": STANDARD_PYPROJECT,
    "python/conftest.py": STANDARD_CONFTEST,
})


def test_python_project_matching_the_standard_has_no_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == ()


def test_python_project_without_sections_reports_what_it_needs() -> None:
    found = tuple(
        python_drift(snapshot({"pyproject.toml": ""}, PYTHON_STANDARDS))
    )
    assert found == issues(
        (
            "pyproject.toml",
            "tool.pytest.addopts:--a",
            "tool.pytest.addopts lacks `--a`; fix: add `--a` to tool.pytest.addopts",
        ),
        (
            "pyproject.toml",
            "tool.pytest.addopts:--b",
            "tool.pytest.addopts lacks `--b`; fix: add `--b` to tool.pytest.addopts",
        ),
        (
            "pyproject.toml",
            "tool.mutmut.pytest_add_cli_args:--m",
            "tool.mutmut.pytest_add_cli_args lacks `--m`; fix: add `--m` to tool.mutmut.pytest_add_cli_args",
        ),
        (
            "pyproject.toml",
            "tool.importlinter.layers",
            "tool.importlinter lacks an exhaustive layers contract; fix: add a `layers` contract with `exhaustive = true`",
        ),
        (
            "tests/conftest.py",
            "hypothesis.fast",
            "hypothesis `fast` runs fewer than 10 cases; fix: set its max_examples to at least 10",
        ),
        (
            "tests/conftest.py",
            "hypothesis.full",
            "hypothesis `full` runs fewer than 1000 cases; fix: set its max_examples to at least 1000",
        ),
    )


WEAK_PYPROJECT = """
[tool.ruff]
exclude = ["a"]
extend-exclude = ["b"]
[tool.ruff.lint]
select = ["E"]
ignore = ["D", "E501"]
extend-ignore = ["F"]
extend-per-file-ignores = {"x" = ["F"]}
exclude = ["c"]
[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "PLR2004"]
"src/**" = ["T201"]
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"sys.argv".msg = "y"
[tool.basedpyright]
typeCheckingMode = "standard"
reportAny = false
reportUnknown = "warning"
strictListInference = true
exclude = ["d"]
ignore = ["e"]
[tool.pytest]
addopts = ["--b"]
[tool.mutmut]
do_not_mutate = ["x"]
only_mutate = ["y"]
do_not_mutate_patterns = ["z"]
pytest_add_cli_args = ["--m"]
[[tool.importlinter.contracts]]
type = "layers"
exhaustive = false
[[tool.importlinter.contracts]]
type = "forbidden"
exhaustive = true
"""


WEAK_CONFTEST = """
from hypothesis import settings
settings.register_profile("fast", max_examples=9)
settings.register_profile("full", max_examples=5000)
"""


def test_python_project_that_weakens_every_check() -> None:
    project = {
        "pyproject.toml": WEAK_PYPROJECT,
        "pkg/tests/conftest.py": WEAK_CONFTEST,
    }
    found = tuple(python_drift(snapshot(project, PYTHON_STANDARDS)))
    lint = "tool.ruff.lint"
    pyright = "tool.basedpyright"
    path = "pyproject.toml"
    assert found == issues(
        (
            path,
            f"{lint}.select:ALL",
            f"{lint}.select lacks `ALL`; fix: add `ALL` to {lint}.select",
        ),
        (
            path,
            f"{lint}.ignore:E501",
            f"{lint}.ignore adds `E501`; fix: remove `E501` from {lint}.ignore",
        ),
        (
            path,
            f"{lint}.per-file-ignores.tests/**:PLR2004",
            f"{lint}.per-file-ignores.tests/** adds `PLR2004`; fix: remove `PLR2004` from {lint}.per-file-ignores.tests/**",
        ),
        (
            path,
            f"{lint}.per-file-ignores.src/**:T201",
            f"{lint}.per-file-ignores.src/** adds `T201`; fix: remove `T201` from {lint}.per-file-ignores.src/**",
        ),
        (
            path,
            f"{lint}.flake8-tidy-imports.banned-api:os.environ",
            f"{lint}.flake8-tidy-imports.banned-api lacks `os.environ`; fix: add `os.environ` to {lint}.flake8-tidy-imports.banned-api",
        ),
        (
            path,
            f"{lint}.extend-ignore",
            f"{lint}.extend-ignore hides code from checks; fix: remove {lint}.extend-ignore",
        ),
        (
            path,
            f"{lint}.extend-per-file-ignores",
            f"{lint}.extend-per-file-ignores hides code from checks; fix: remove {lint}.extend-per-file-ignores",
        ),
        (
            path,
            f"{lint}.exclude",
            f"{lint}.exclude hides code from checks; fix: remove {lint}.exclude",
        ),
        (
            path,
            "tool.ruff.exclude",
            "tool.ruff.exclude hides code from checks; fix: remove tool.ruff.exclude",
        ),
        (
            path,
            "tool.ruff.extend-exclude",
            "tool.ruff.extend-exclude hides code from checks; fix: remove tool.ruff.extend-exclude",
        ),
        (
            path,
            "tool.ruff.preview",
            "tool.ruff.preview is off; fix: set it to true",
        ),
        (
            path,
            f"{pyright}.typeCheckingMode",
            f"{pyright}.typeCheckingMode is not `all`; fix: set it to `all`",
        ),
        (
            path,
            f"{pyright}.reportUnknown",
            f"{pyright}.reportUnknown weakens a check; fix: remove {pyright}.reportUnknown",
        ),
        (
            path,
            f"{pyright}.exclude",
            f"{pyright}.exclude hides code from checks; fix: remove {pyright}.exclude",
        ),
        (
            path,
            f"{pyright}.ignore",
            f"{pyright}.ignore hides code from checks; fix: remove {pyright}.ignore",
        ),
        (
            path,
            "tool.pytest.addopts:--a",
            "tool.pytest.addopts lacks `--a`; fix: add `--a` to tool.pytest.addopts",
        ),
        (
            path,
            "tool.mutmut.do_not_mutate",
            "tool.mutmut.do_not_mutate hides code from checks; fix: remove tool.mutmut.do_not_mutate",
        ),
        (
            path,
            "tool.mutmut.only_mutate",
            "tool.mutmut.only_mutate hides code from checks; fix: remove tool.mutmut.only_mutate",
        ),
        (
            path,
            "tool.mutmut.do_not_mutate_patterns",
            "tool.mutmut.do_not_mutate_patterns hides code from checks; fix: remove tool.mutmut.do_not_mutate_patterns",
        ),
        (
            path,
            "tool.importlinter.layers",
            "tool.importlinter lacks an exhaustive layers contract; fix: add a `layers` contract with `exhaustive = true`",
        ),
        (
            "pkg/tests/conftest.py",
            "hypothesis.fast",
            "hypothesis `fast` runs fewer than 10 cases; fix: set its max_examples to at least 10",
        ),
    )


def test_a_python_project_s_vulture_config_is_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT
        + '[tool.vulture]\nignore_names = ["_never_called"]\n',
        "tests/conftest.py": STANDARD_CONFTEST,
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == refused((
        "pyproject.toml",
        "tool.vulture would take code out of unused, and vulture never reads it; fix: remove tool.vulture, or name the items it kept in an `unused` exception",
    ))


def test_a_python_file_s_all_is_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
        "src/ordered/extra.py": (
            'def never_called():\n    return 1\n\n\n__all__ = ("never_called",)\n'
        ),
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == refused((
        "src/ordered/extra.py",
        "__all__ would keep its names out of unused; fix: remove __all__, or name a library's public items in an `unused` exception",
    ))


def alias_drift(path: str, imports: str) -> FrozenList[Issue]:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
        path: imports,
    }
    return FrozenList(python_drift(snapshot(project, PYTHON_STANDARDS)))


def test_python_drift_ignores_layers_when_the_standard_has_none() -> None:
    standards = {"python/pyproject.toml": "", "python/conftest.py": ""}
    assert (
        tuple(python_drift(snapshot({"pyproject.toml": ""}, standards))) == ()
    )


def test_python_profiles_merge_across_conftests() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "a/conftest.py": WEAK_CONFTEST,
        "b/conftest.py": STANDARD_CONFTEST,
    }
    assert tuple(python_drift(snapshot(project, PYTHON_STANDARDS))) == ()


def test_hypothesis_profiles() -> None:
    text = (
        "settings.register_profile('a', max_examples=3, deadline=None)\n"
        "settings.register_profile('b', deadline=None)\n"
        "settings.register_profile(name, max_examples=4)\n"
        "settings.register_profile('c', max_examples=n)\n"
        "settings.register_profile(1, max_examples=5)\n"
        "settings.register_profile()\n"
        "register_profile('d', max_examples=6)\n"
        "other.thing('e', max_examples=7)\n"
    )
    assert hypothesis_profiles(text) == {"a": 3}
    assert hypothesis_profiles(None) == {}


@pytest.mark.parametrize(
    ("project", "expected"),
    [
        ("[tool.ruff]\nline-length = 100\n", ()),
        (
            '[tool.ruff]\nline-length = 100\n[tool.ruff.lint.per-file-ignores]\n"t/**" = ["S101"]\n',
            (
                (
                    "pyproject.toml",
                    "tool.ruff.lint.per-file-ignores.t/**:S101",
                    "tool.ruff.lint.per-file-ignores.t/** adds `S101`; fix: remove `S101` from tool.ruff.lint.per-file-ignores.t/**",
                ),
            ),
        ),
    ],
)
def test_ruff_settings_either_side_leaves_out_are_empty(
    project: str, expected: Sequence[tuple[str, str, str]]
) -> None:
    standards = {"python/pyproject.toml": "[tool.ruff]\nline-length = 88\n"}
    found = python_drift(snapshot({"pyproject.toml": project}, standards))
    assert tuple(found) == issues(*expected)


def test_a_malformed_python_standard_is_named() -> None:
    standards = {"python/pyproject.toml": "[tool.ruff]\npreview = 1\n"}
    with pytest.raises(InvalidInputError, match=r"python/pyproject\.toml"):
        _ = tuple(python_drift(snapshot({"pyproject.toml": ""}, standards)))


def test_a_pyw_script_s_all_and_aliases_are_drift() -> None:
    project = {
        "pyproject.toml": STANDARD_PYPROJECT,
        "tests/conftest.py": STANDARD_CONFTEST,
        "tools/run.pyw": "import os as os\n__all__ = ()\n",
    }
    found = python_drift(snapshot(project, PYTHON_STANDARDS))
    assert tuple(issue.path for issue in found) == (
        "tools/run.pyw",
        "tools/run.pyw",
    )


def test_ruff_lists_one_side_leaves_out_are_empty() -> None:
    standards = {"python/pyproject.toml": '[tool.ruff.lint]\nselect = ["E"]\n'}
    project = {"pyproject.toml": '[tool.ruff.lint]\nignore = ["D"]\n'}
    assert tuple(python_drift(snapshot(project, standards))) == issues(
        (
            "pyproject.toml",
            "tool.ruff.lint.select:E",
            "tool.ruff.lint.select lacks `E`; fix: add `E` to tool.ruff.lint.select",
        ),
        (
            "pyproject.toml",
            "tool.ruff.lint.ignore:D",
            "tool.ruff.lint.ignore adds `D`; fix: remove `D` from tool.ruff.lint.ignore",
        ),
    )


def alias_issue(path: str, name: str, alias: str) -> tuple[str, str]:
    return (
        path,
        f"`{name} as {alias}` would keep {name} out of unused; fix: import it without `as`, or name a library's public items in an `unused` exception",
    )


def test_a_redundant_alias_in_a_package_s_init_is_drift() -> None:
    path = "src/ordered/__init__.py"
    found = alias_drift(
        path, "from .extra import never_called as never_called\n"
    )
    assert found == refused(alias_issue(path, "never_called", "never_called"))


def test_a_redundant_alias_of_a_module_is_drift() -> None:
    found = alias_drift("src/ordered/extra.py", "import json as json\n")
    assert found == refused(alias_issue("src/ordered/extra.py", "json", "json"))


def test_a_renaming_alias_in_a_package_s_init_is_refused() -> None:
    path = "src/ordered/__init__.py"
    found = alias_drift(path, "from .extra import never_called as nc\n")
    assert found == refused(alias_issue(path, "never_called", "nc"))


def test_a_renaming_alias_of_a_module_in_a_package_s_init_is_refused() -> None:
    found = alias_drift("__init__.py", "import json as encoding\n")
    assert found == refused(alias_issue("__init__.py", "json", "encoding"))


def test_a_renaming_alias_a_package_s_init_reads_is_not_drift() -> None:
    found = alias_drift(
        "src/ordered/__init__.py",
        (
            "from collections.abc import Set as AbstractSet\n\n\n"
            "class Ordered(AbstractSet[int]):\n    pass\n"
        ),
    )
    assert found == refused()


def test_a_renaming_alias_outside_a_package_s_init_is_not_drift() -> None:
    for path in ("src/ordered/extra.py", "src/ordered/not__init__.py"):
        found = alias_drift(path, "import json as encoding\n")
        assert found == refused()
