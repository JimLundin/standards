import ast

from ordered.types import FrozenList
from standards_rust.rules.drift import RUST
from standards_rust.rules.rust_syntax import type_issues
from standards_testkit.helpers import entry

from checks.base.comments import named_children, rust_source
from checks.rules.repository.policy import Policy
from checks.rules.repository.use_paths import rust_imports
from tests.texts import clippy_config
from tests.texts import policy_run as run

BANS = clippy_config(
    'disallowed-types = [{ path = "serde_json::Value", reason = "fix: use a declared type" }]'
).disallowed_types


def test_disallowed_type_imports_and_qualified_constructors() -> None:
    source = rust_source(
        """\
use {serde_json::{Value as Dynamic, json}};
fn packet() {
    let _ = Dynamic::Null;
    let _ = ::serde_json /* codec */ ::r#Value::Null;
    let _ = local::Value::Null;
    let _ = "serde_json::Value::Null";
}
"""
    )
    issues = tuple(type_issues({"src/lib.rs": source}, BANS))
    assert tuple(issue.path for issue in issues) == (
        "src/lib.rs:1",
        "src/lib.rs:4",
    )
    first, _ = issues
    assert first.message == (
        "[record-format] uses a disallowed type `serde_json::Value`; fix: use a declared type"
    )


def test_required_external_value_has_a_file_scoped_exception() -> None:
    source = "fn packet() { let _ = serde_json::Value::Null; }"
    result = run(
        Policy(RUST, "/std", FrozenList(("vendor.rs", "internal.rs"))),
        {
            "vendor.rs": source,
            "internal.rs": source,
            "exceptions.toml": entry("vendor.rs", "record-format"),
            "/std/packages/rust/config/clippy.toml": 'disallowed-types = [{ path = "serde_json::Value" }]',
        },
    )
    assert result.status == 1
    diagnostic, summary = result.lines
    assert diagnostic.startswith("internal.rs:1:")
    assert summary == "Found 1 issues"


def test_every_record_format_crate_is_checked_and_others_are_not() -> None:
    bans = clippy_config(
        'disallowed-types = ["toml::Value", "ciborium::Value", "rmpv::Value", "std::rc::Rc"]'
    ).disallowed_types
    source = rust_source(
        """\
fn f() {
    let _ = toml::Value::Integer(1);
    let _ = ciborium::Value::Null;
    let _ = rmpv::Value::Nil;
    let _ = std::rc::Rc::new(1);
}
"""
    )
    issues = tuple(type_issues({"src/lib.rs": source}, bans))
    assert tuple((issue.path, issue.message) for issue in issues) == tuple(
        (
            f"src/lib.rs:{line}",
            f"[record-format] uses a disallowed type `{path}`; fix: choose an allowed type",
        )
        for line, path in (
            (2, "toml::Value"),
            (3, "ciborium::Value"),
            (4, "rmpv::Value"),
        )
    )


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


def test_importing_a_member_of_a_disallowed_type_is_caught() -> None:
    source = rust_source("use serde_json::{Value::Null};\n")
    issues = tuple(type_issues({"src/lib.rs": source}, BANS))
    assert tuple(issue.path for issue in issues) == ("src/lib.rs:1",)


def test_only_rust_files_are_checked() -> None:
    source = rust_source("use serde_json::Value;\n")
    assert not tuple(type_issues({"src/lib.txt": source}, BANS))
