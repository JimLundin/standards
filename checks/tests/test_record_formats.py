import pytest

from checks.core.policy import run
from checks.core.record_formats import lines
from tests.helpers import entry, inputs


@pytest.mark.parametrize(
    ("language", "file", "text"),
    [
        (
            "python",
            "data.py",
            """
path.write_text('|'.join(fields))
path.read_text().strip().split('|')
print('|'.join(fields))
result.stdout.split('|')
""",
        ),
        (
            "rust",
            "data.rs",
            """
fn data() {
    std::fs::write(path, fields.join("|"))?;
    fs::read_to_string(path)?.trim().split_once('|');
    println!("{}", fields.join("|"));
    stdout.split('|');
}
""".strip(),
        ),
        (
            "typescript",
            "data.ts",
            """
await fs.writeFile(path, fields.join("|"));
(await fs.readFile(path, "utf8")).trim().split("|");
console.log(fields.join("|"));
result.stdout.split("|");
""",
        ),
    ],
)
def test_only_flags_delimiters_at_file_io(
    language: str, file: str, text: str
) -> None:
    assert tuple(lines(language, file, text)) == (2, 3)


def test_policy_honors_path_scoped_format_exception() -> None:
    source = "path.write_text(','.join(columns))\n"
    outcome = run(
        ("python", "/standards", "external.py", "internal.py"),
        inputs({
            "exceptions.toml": entry(
                "external.py",
                "record-format",
                "vendor requires delimited input",
            ),
            "external.py": source,
            "internal.py": source,
        }),
    )
    assert outcome.status == 1
    assert outcome.lines == (
        (
            "internal.py:1: [record-format] handwritten delimited file record;"
            " fix: use a codec with a declared record type"
        ),
        "Found 1 issues",
    )
