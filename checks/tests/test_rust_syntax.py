from checks.core.clippy import clippy_config
from checks.core.comments import rust_source
from checks.core.rust_syntax import type_issues

BANS = clippy_config(
    'disallowed-types = [{ path = "serde_json::Value", reason = "fix: use a declared type" }]'
).disallowed_types


def test_disallowed_type_imports_and_qualified_constructors() -> None:
    source = rust_source(
        "use {serde_json::{Value as Dynamic, json}};\n"
        "fn packet() {\n"
        "    let _ = Dynamic::Null;\n"
        "    let _ = ::serde_json /* codec */ ::r#Value::Null;\n"
        "    let _ = local::Value::Null;\n"
        '    let _ = "serde_json::Value::Null";\n'
        "}\n"
    )
    issues = tuple(type_issues({"src/lib.rs": source}, BANS))
    assert tuple(issue.path for issue in issues) == (
        "src/lib.rs:1",
        "src/lib.rs:4",
    )
    assert issues[0].message == (
        "uses a disallowed type `serde_json::Value`; fix: use a declared type"
    )
