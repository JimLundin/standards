from ast import Expr, If, ImportFrom, expr, parse, walk

from std.collections import FrozenList, FrozenOrderedDict

from checks.base.imports import (
    ImportStatement,
    Module,
    Parsed,
    Source,
    edges_of,
    imported,
    launches,
    named,
    parsed,
    parsings,
    paths_of,
    resolve,
    source,
)
from checks.base.modules import module_name


def test_a_source_names_the_module_its_path_holds() -> None:
    assert source("src/checks/base/imports.py") == Source(
        module=module_name("checks.base.imports")
    )
    assert source("src/checks/base/__init__.py") == Source(
        module=module_name("checks.base"), package=True
    )
    assert source("tests/test_core.py") == Source(
        module=module_name("tests.test_core")
    )
    assert source("tests/__init__.py") == Source(
        module=module_name("tests"), package=True
    )
    assert source("tool.py") == Source(module=module_name("tool"))
    assert source("lib/src/app.py") == Source(module=module_name("lib.src.app"))


def first(text: str) -> ImportFrom:
    (node,) = parse(text).body
    assert isinstance(node, ImportFrom)
    return node


def test_a_relative_import_resolves_against_its_module() -> None:
    module = Source(module=module_name("app.core.part"))
    package = Source(module=module_name("app.core"), package=True)
    assert str(resolve(first("from os import path"), origin=module)) == "os"
    assert str(resolve(first("from . import x"), origin=module)) == "app.core"
    assert (
        str(resolve(first("from .near import x"), origin=module))
        == "app.core.near"
    )
    assert str(resolve(first("from .. import x"), origin=module)) == "app"
    assert (
        str(resolve(first("from ..far import x"), origin=module)) == "app.far"
    )
    assert str(resolve(first("from . import x"), origin=package)) == "app.core"
    assert (
        str(resolve(first("from .inner import x"), origin=package))
        == "app.core.inner"
    )
    assert str(resolve(first("from .. import x"), origin=package)) == "app"
    assert str(resolve(first("from ...top import x"), origin=module)) == "top"


def test_every_import_yields_its_statement_module_and_members() -> None:
    tree = parse("import a.b, c\nif True:\n    from .d import e, f\n")
    plain, nested = tree.body
    assert isinstance(nested, If)
    (inner,) = nested.body
    assert FrozenList(
        imported(tree, origin=Source(module=module_name("app.core")))
    ) == (
        ImportStatement(
            statement=plain, module=module_name("a.b"), members=FrozenList()
        ),
        ImportStatement(
            statement=plain, module=module_name("c"), members=FrozenList()
        ),
        ImportStatement(
            statement=inner,
            module=module_name("app.d"),
            members=FrozenList(map(module_name, ("app.d.e", "app.d.f"))),
        ),
    )


def test_a_name_is_enclosed_by_each_of_its_packages() -> None:
    assert FrozenList(map(str, module_name("a.b.c").enclosing())) == (
        "a.b.c",
        "a.b",
        "a",
    )
    assert FrozenList(map(str, module_name("a").enclosing())) == ("a",)


def test_named_lists_the_imported_modules_their_packages_and_members() -> None:
    tree = parse("import a.b\nfrom .d import e\n")
    origin = Source(module=module_name("app.core"))
    assert FrozenList(
        map(str, named(FrozenList(walk(tree)), origin=origin))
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
    found = parsed(
        Module(
            path="app/core.py",
            origin=Source(module=module_name("app.core")),
            text=text,
        )
    )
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
    origin = Source(module=module_name("app"))
    found = parsed(
        Module(path="a.py", origin=origin, text="import a.b\nimport a\n")
    )
    assert found == Parsed(
        names=FrozenList(map(module_name, ("a.b", "a"))), dynamic=False
    )
    launching = parsed(
        Module(path="b.py", origin=origin, text="import runpy\n")
    )
    assert launching == Parsed(
        names=FrozenList(map(module_name, ("runpy",))), dynamic=True
    )
    assert parsed(Module(path="c.py", origin=origin, text="import (\n")) is None


def test_edges_join_each_parsed_module_to_the_modules_it_names() -> None:
    modules = FrozenList((
        Module(
            path="src/app/a.py",
            origin=source("src/app/a.py"),
            text="from app import b\n",
        ),
        Module(
            path="src/app/b.py",
            origin=source("src/app/b.py"),
            text="import os\n",
        ),
        Module(
            path="src/app/c.py",
            origin=source("src/app/c.py"),
            text="import (\n",
        ),
        Module(path="other/app/b.py", origin=source("src/app/b.py"), text=""),
    ))
    assert FrozenOrderedDict(paths_of(modules)) == FrozenOrderedDict({
        module_name("app.b"): "src/app/b.py",
        module_name("app.c"): "src/app/c.py",
        module_name("app.a"): "src/app/a.py",
    })
    found = parsings(modules)
    assert FrozenOrderedDict(found) == FrozenOrderedDict({
        "src/app/a.py": Parsed(
            names=FrozenList(map(module_name, ("app", "app.b"))), dynamic=False
        ),
        "src/app/b.py": Parsed(
            names=FrozenList(map(module_name, ("os",))), dynamic=False
        ),
        "src/app/c.py": None,
        "other/app/b.py": Parsed(names=FrozenList(), dynamic=False),
    })
    assert FrozenOrderedDict(
        edges_of(modules, found=found)
    ) == FrozenOrderedDict({
        "src/app/a.py": FrozenList(("src/app/b.py",)),
        "src/app/b.py": FrozenList(),
        "other/app/b.py": FrozenList(),
    })
