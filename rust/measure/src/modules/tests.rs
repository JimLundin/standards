use std::fs;
use std::io;
use std::path::Path;

use serde_json::Value;

use super::measure;

const FILES: [(&str, &str); 10] = [
    (
        "src/main.rs",
        "mod a; mod b; #[path = \"other/c.rs\"] mod c;
         mod inline { mod d; #[path = \"e.rs\"] mod renamed; }
         mod r#broken; mod missing;
         #[cfg(test)] mod tests;
         fn main() { if a {} }",
    ),
    ("src/a.rs", "mod child; fn a() {}"),
    ("src/a/child.rs", "fn a_child() {}"),
    ("src/b/mod.rs", "mod child; fn b() {}"),
    ("src/b/child.rs", "fn b_child() {}"),
    ("src/other/c.rs", "mod child; fn c() {}"),
    ("src/other/child.rs", "fn c_child() {}"),
    ("src/inline/d.rs", "fn d() {}"),
    ("src/inline/e.rs", "fn e() {}"),
    ("src/broken.rs", "fn broken() -> {}"),
];

fn text(record: &Value, key: &str) -> String {
    record[key].as_str().unwrap_or_default().to_owned()
}

fn found(root: &Path, record: &Value) -> (String, String) {
    let path = text(record, "path");
    let relative = path.trim_start_matches(&*root.to_string_lossy());
    let error = text(record, "error");
    let line = error.starts_with("line 1: ").then_some("syntax error");
    (
        relative.to_owned(),
        line.map_or_else(|| text(record, "function"), str::to_owned),
    )
}

fn walked(root: &Path) -> io::Result<Vec<(String, String)>> {
    FILES.iter().try_for_each(|(path, contents)| {
        let file = root.join(path);
        fs::create_dir_all(file.parent().unwrap_or(root))?;
        fs::write(file, contents)
    })?;
    let records = measure(&root.join("src/main.rs"));
    fs::remove_dir_all(root)?;
    Ok(records.iter().map(|record| found(root, record)).collect())
}

#[test]
fn modules_are_followed_from_the_root() -> io::Result<()> {
    let root = std::env::temp_dir()
        .join(format!("rust-decisions-{}", std::process::id()));
    let expected = [
        ("/src/main.rs", "main"),
        ("/src/a.rs", "a"),
        ("/src/a/child.rs", "a_child"),
        ("/src/b/mod.rs", "b"),
        ("/src/b/child.rs", "b_child"),
        ("/src/other/c.rs", "c"),
        ("/src/other/child.rs", "c_child"),
        ("/src/inline/d.rs", "d"),
        ("/src/inline/e.rs", "e"),
        ("/src/broken.rs", "syntax error"),
        ("/src/missing/mod.rs", ""),
    ]
    .map(|(path, name)| (path.to_owned(), name.to_owned()));
    assert_eq!(walked(&root)?, expected);
    Ok(())
}
