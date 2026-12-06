import ast

from ordered.types import FrozenList

from checks.base.comments import named_children, rust_source
from checks.rules.repository.use_paths import rust_imports


def test_imports_name_what_each_use_binds() -> None:
    syntax = rust_source(
        """\
use a::b::*;
use a::{*};
use a::{self as e, f::g as h};
use a::b;
use ::{c, d::i};
"""
    ).syntax
    assert syntax is not None
    assert not isinstance(syntax, ast.Module)
    assert FrozenList(
        FrozenList(rust_imports(node))
        for node in named_children(syntax)
        if node.type == "use_declaration"
    ) == (
        (("*", "a::b"),),
        (("*", "a"),),
        (("e", "a"), ("h", "a::f::g")),
        (("b", "a::b"),),
        (("c", "c"), ("i", "d::i")),
    )


def test_imports_drop_the_raw_prefix_of_each_segment() -> None:
    syntax = rust_source("use ::r#a::r#b;\nuse r#c;\n").syntax
    assert syntax is not None
    assert not isinstance(syntax, ast.Module)
    assert FrozenList(
        FrozenList(rust_imports(node))
        for node in named_children(syntax)
        if node.type == "use_declaration"
    ) == ((("b", "a::b"),), (("c", "c"),))
