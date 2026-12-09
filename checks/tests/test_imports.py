from ast import Expr, If, ImportFrom, expr, parse, walk

from standards_runtime.ordered import FrozenList, FrozenOrderedDict

from checks.base.imports import (
    ImportStatement,
    Module,
    Parsed,
    Source,
    edges_of,
    enclosing,
    imported,
    launches,
    named,
    parsed,
    parsings,
    paths_of,
    resolve,
    source,
)


def test_a_source_names_the_module_its_path_holds() -> None:
    assert source("src/checks/base/imports.py") == Source("checks.base.imports")
    assert source("src/checks/base/__init__.py") == Source(
        "checks.base", package=True
    )
    assert source("tests/test_core.py") == Source("tests.test_core")
    assert source("tests/__init__.py") == Source("tests", package=True)
    assert source("tool.py") == Source("tool")
    assert source("lib/src/app.py") == Source("lib.src.app")


def first(text: str) -> ImportFrom:
    (node,) = parse(text).body
    assert isinstance(node, ImportFrom)
    return node


def test_a_relative_import_resolves_against_its_module() -> None:
    module = Source("app.core.part")
    package = Source("app.core", package=True)
    assert resolve(first("from os import path"), origin=module) == "os"
    assert resolve(first("from . import x"), origin=module) == "app.core"
    assert (
        resolve(first("from .near import x"), origin=module) == "app.core.near"
    )
    assert resolve(first("from .. import x"), origin=module) == "app"
    assert resolve(first("from ..far import x"), origin=module) == "app.far"
    assert resolve(first("from . import x"), origin=package) == "app.core"
    assert (
        resolve(first("from .inner import x"), origin=package)
        == "app.core.inner"
    )
    assert resolve(first("from .. import x"), origin=package) == "app"
    assert resolve(first("from ...top import x"), origin=module) == "top"


def test_every_import_yields_its_statement_module_and_members() -> None:
    tree = parse("import a.b, c\nif True:\n    from .d import e, f\n")
    plain, nested = tree.body
    assert isinstance(nested, If)
    (inner,) = nested.body
    assert FrozenList(imported(tree, origin=Source("app.core"))) == (
        ImportStatement(plain, "a.b", FrozenList()),
        ImportStatement(plain, "c", FrozenList()),
        ImportStatement(inner, "app.d", FrozenList(("app.d.e", "app.d.f"))),
    )


def test_a_name_is_enclosed_by_each_of_its_packages() -> None:
    assert FrozenList(enclosing("a.b.c")) == ("a.b.c", "a.b", "a")
    assert FrozenList(enclosing("a")) == ("a",)


def test_named_lists_the_imported_modules_their_packages_and_members() -> None:
    tree = parse("import a.b\nfrom .d import e\n")
    assert FrozenList(
        named(FrozenList(walk(tree)), origin=Source("app.core"))
    ) == ("a.b", "a", "app.d", "app", "app.d.e")


def node(text: str) -> expr:
    (statement,) = parse(text).body
    assert isinstance(statement, Expr)
    return statement.value


def test_a_launch_is_a_dunder_import_or_a_module_flag() -> None:
    assert launches(node("__import__"))
    assert launches(node("'-m'"))
    assert not launches(node("other"))
    assert not launches(node("'-x'"))
    assert not launches(node("1"))
    assert not launches(node("a.b"))


def is_dynamic(text: str) -> bool:
    found = parsed(Module("app/core.py", Source("app.core"), text))
    return found is not None and found.dynamic


def test_a_module_is_dynamic_when_it_imports_or_launches_a_module() -> None:
    assert is_dynamic("import importlib")
    assert is_dynamic("import importlib.resources.abc")
    assert is_dynamic("from runpy import run_module")
    assert is_dynamic("from subprocess.x import y")
    assert is_dynamic("__import__('os')")
    assert is_dynamic("run(['python', '-m', 'app'])")
    assert not is_dynamic("import os.path\nfrom app import importlib\n")
    assert not is_dynamic("from . import subprocess")
    assert not is_dynamic("run('python')")


def test_a_parse_holds_unique_names_and_whether_it_is_dynamic() -> None:
    origin = Source("app")
    found = parsed(Module("a.py", origin, "import a.b\nimport a\n"))
    assert found == Parsed(FrozenList(("a.b", "a")), dynamic=False)
    launching = parsed(Module("b.py", origin, "import runpy\n"))
    assert launching == Parsed(FrozenList(("runpy",)), dynamic=True)
    assert parsed(Module("c.py", origin, "import (\n")) is None


def test_edges_join_each_parsed_module_to_the_modules_it_names() -> None:
    modules = FrozenList((
        Module("src/app/a.py", source("src/app/a.py"), "from app import b\n"),
        Module("src/app/b.py", source("src/app/b.py"), "import os\n"),
        Module("src/app/c.py", source("src/app/c.py"), "import (\n"),
        Module("other/app/b.py", source("src/app/b.py"), ""),
    ))
    assert FrozenOrderedDict(paths_of(modules)) == {
        "app.b": "src/app/b.py",
        "app.c": "src/app/c.py",
        "app.a": "src/app/a.py",
    }
    found = parsings(modules)
    assert FrozenOrderedDict(found) == {
        "src/app/a.py": Parsed(FrozenList(("app", "app.b")), dynamic=False),
        "src/app/b.py": Parsed(FrozenList(("os",)), dynamic=False),
        "src/app/c.py": None,
        "other/app/b.py": Parsed(FrozenList(), dynamic=False),
    }
    assert FrozenOrderedDict(edges_of(modules, found=found)) == {
        "src/app/a.py": FrozenList(("src/app/b.py",)),
        "src/app/b.py": FrozenList(),
        "other/app/b.py": FrozenList(),
    }
