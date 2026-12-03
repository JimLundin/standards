from ordered.types import FrozenList

from checks.base.comments import rust_source
from checks.rules.repository.policy import Policy
from checks.rules.rust.rust_syntax import type_issues
from tests.helpers import entry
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
        Policy("rust", "/std", FrozenList(("vendor.rs", "internal.rs"))),
        {
            "vendor.rs": source,
            "internal.rs": source,
            "exceptions.toml": entry("vendor.rs", "record-format"),
            "/std/rust/clippy.toml": 'disallowed-types = [{ path = "serde_json::Value" }]',
        },
    )
    assert result.status == 1
    diagnostic, summary = result.lines
    assert diagnostic.startswith("internal.rs:1:")
    assert summary == "Found 1 issues"
