from pathlib import PurePosixPath
from typing import Final
lazy from collections.abc import Mapping

from checks.base.imports import Module, source
from checks.base.schema import EMPTY_MAPPING
from std.collections import FrozenList, FrozenOrderedDict

from standards_python.rules.reach import Located, located, reached

SOURCES: Final = FrozenList((
    "src/app/__init__.py",
    "src/app/core.py",
    "src/app/shell.py",
    "src/app/deep/__init__.py",
    "src/app/deep/leaf.py",
))
FILES: Final = FrozenOrderedDict({
    "src/app/__init__.py": "",
    "src/app/core.py": "from .deep import leaf\n",
    "src/app/shell.py": "import app.core\n",
    "src/app/deep/__init__.py": "",
    "src/app/deep/leaf.py": "X = 1\n",
})


def modules(files: Mapping[str, str]) -> FrozenList[Module]:
    return FrozenList(
        Module(path=path, origin=source(path), text=text)
        for path, text in files.items()
    )


def reach_of(tests: Mapping[str, str]) -> Mapping[str, FrozenList[str]]:
    found = reached(
        modules(FrozenOrderedDict({**FILES, **tests})),
        sources=SOURCES,
        tests=FrozenList(tests),
    )
    return FrozenOrderedDict({
        path: closure for path, closure in found.items() if path in tests
    })


def test_a_module_reaches_what_it_imports() -> None:
    found = reached(modules(FILES), sources=SOURCES, tests=())
    assert found.get("src/app/shell.py") == (
        "src/app/__init__.py",
        "src/app/core.py",
        "src/app/shell.py",
        "src/app/deep/__init__.py",
        "src/app/deep/leaf.py",
    )


def test_a_test_reaches_what_its_imports_reach() -> None:
    test = "from app import core\nNAME = 'core'\n"
    assert reach_of(
        FrozenOrderedDict({"tests/test_core.py": test})
    ) == FrozenOrderedDict({
        "tests/test_core.py": (
            "src/app/__init__.py",
            "src/app/core.py",
            "src/app/deep/__init__.py",
            "src/app/deep/leaf.py",
        )
    })


def test_an_import_statement_reaches_its_enclosing_packages() -> None:
    assert reach_of(
        FrozenOrderedDict({"tests/test_leaf.py": "import app.deep.leaf\n"})
    ) == FrozenOrderedDict({
        "tests/test_leaf.py": (
            "src/app/__init__.py",
            "src/app/deep/__init__.py",
            "src/app/deep/leaf.py",
        )
    })


def test_a_test_that_imports_nothing_of_ours_reaches_nothing() -> None:
    assert reach_of(
        FrozenOrderedDict({"tests/test_other.py": "import json\n"})
    ) == FrozenOrderedDict({"tests/test_other.py": ()})


def test_a_helper_test_module_passes_its_reach_on() -> None:
    found = reach_of(
        FrozenOrderedDict({
            "tests/helpers.py": "from app.deep.leaf import X\n",
            "tests/test_helped.py": "from tests.helpers import X\n",
        })
    )
    assert found.get("tests/test_helped.py") == found.get("tests/helpers.py")
    assert "src/app/deep/leaf.py" in found.get("tests/test_helped.py", ())


def test_a_conftest_reaches_through_every_test_and_is_not_mapped() -> None:
    found = reach_of(
        FrozenOrderedDict({
            "tests/conftest.py": "import app.shell\n",
            "tests/test_other.py": "import json\n",
        })
    )
    assert FrozenList(found) == ("tests/test_other.py",)
    assert "src/app/shell.py" in found.get("tests/test_other.py", ())


def test_dynamic_imports_and_launches_reach_every_module() -> None:
    for text in (
        "import importlib\n",
        "from importlib import import_module\n",
        "import importlib.util\n",
        "import subprocess\n",
        "import runpy\n",
        "__import__('app')\n",
        "ARGS = ['python', '-m', 'app']\n",
    ):
        assert (
            reach_of(FrozenOrderedDict({"tests/test_dynamic.py": text}))
            == EMPTY_MAPPING
        ), text


def test_a_dynamic_helper_makes_its_importers_reach_every_module() -> None:
    found = reach_of(
        FrozenOrderedDict({
            "tests/launch.py": "import subprocess\n",
            "tests/test_cli.py": "from tests import launch\n",
            "tests/test_core.py": "from app import core\n",
        })
    )
    assert FrozenList(found) == ("tests/test_core.py",)


def test_a_dynamic_source_does_not_widen_a_test() -> None:
    files = FrozenOrderedDict({
        **FILES,
        "src/app/shell.py": "import subprocess\n",
    })
    tests = FrozenOrderedDict({"tests/test_shell.py": "import app.shell\n"})
    found = reached(
        modules(FrozenOrderedDict({**files, **tests})),
        sources=SOURCES,
        tests=FrozenList(tests),
    )
    assert found.get("tests/test_shell.py") == (
        "src/app/__init__.py",
        "src/app/shell.py",
    )


def test_a_test_that_does_not_parse_reaches_every_module() -> None:
    assert (
        reach_of(FrozenOrderedDict({"tests/test_broken.py": "def (\n"}))
        == EMPTY_MAPPING
    )


def test_a_test_without_a_module_reaches_every_module() -> None:
    found = reached(
        modules(FILES), sources=SOURCES, tests=FrozenList(("tests/test_x.py",))
    )
    assert "tests/test_x.py" not in found


def test_the_first_module_of_a_name_wins() -> None:
    shadow = Module(
        path="../other/src/app/core.py",
        origin=source("src/app/core.py"),
        text="",
    )
    tests = FrozenOrderedDict({"tests/test_core.py": "import app.core\n"})
    found = reached(
        FrozenList((*modules(FrozenOrderedDict({**FILES, **tests})), shadow)),
        sources=SOURCES,
        tests=FrozenList(tests),
    )
    assert "src/app/deep/leaf.py" in found.get("tests/test_core.py", ())


def test_a_module_of_another_package_carries_the_reach_through() -> None:
    other = Module(
        path="/work/kit/src/kit/__init__.py",
        origin=source("src/kit/__init__.py"),
        text="from app import shell\n",
    )
    tests = FrozenOrderedDict({"tests/test_kit.py": "import kit\n"})
    found = reached(
        FrozenList((*modules(FrozenOrderedDict({**FILES, **tests})), other)),
        sources=SOURCES,
        tests=FrozenList(tests),
    )
    assert "src/app/shell.py" in found.get("tests/test_kit.py", ())


def test_a_dependency_file_is_named_inside_its_folder() -> None:
    found = located(
        "/work",
        found=FrozenList((
            Located(
                folder=PurePosixPath("kit"),
                path=PurePosixPath("kit/src/kit/a.py"),
                text="A = 1\n",
            ),
            Located(
                folder=PurePosixPath(),
                path=PurePosixPath("src/top/b.py"),
                text="B = 1\n",
            ),
            Located(
                folder=PurePosixPath("kit"),
                path=PurePosixPath("kit/src/kit/gone.py"),
                text=None,
            ),
        )),
    )
    assert FrozenList((m.path, str(m.origin.module)) for m in found) == (
        ("/work/kit/src/kit/a.py", "kit.a"),
        ("/work/src/top/b.py", "top.b"),
    )
