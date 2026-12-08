import pytest
from ordered.types import FrozenList

from standards_rust.rules.policy import record_lines
from standards_rust.rules.sources import parse


@pytest.mark.parametrize(
    ("file", "text", "expected"),
    [
        (
            "data.rs",
            """
use std::fs::{read_to_string as read, write, self as disk};

fn data() {
    std::fs::write(path, fields.join("|"))?;
    read(path)?.trim().split_once('|');
    write(path, fields.join("|"))?;
    disk::write(path, fields.join("|"))?;
    fs::read_to_string(path)?.trim().split_once('|');
    println!("{}", fields.join("|"));
    stdout.split('|');
}
""",
            FrozenList((5, 6, 7, 8)),
        )
    ],
)
def test_only_flags_delimiters_at_file_io(
    file: str, text: str, expected: FrozenList[int]
) -> None:
    assert FrozenList(record_lines(parse(file, text))) == expected


@pytest.mark.parametrize(
    ("file", "text", "flagged"),
    [
        (
            "a.rs",
            (
                "use std::fs::read_to_string as read;\n"
                "fn f() { read(path)?.splitn(2, '|'); }\n"
            ),
            True,
        ),
        (
            "a.rs",
            (
                "use std::fs::read_to_string as read;\n"
                "fn f() { read(path)?.to_lowercase().split_once('|'); }\n"
            ),
            False,
        ),
        (
            "a.rs",
            (
                "use std::fs::write;\n"
                'fn f() { write(path, &fields.join("|")); }\n'
            ),
            True,
        ),
        (
            "a.rs",
            (
                "use std::fs::write;\n"
                'fn f() { write(path, &mut (fields.join("|"))); }\n'
            ),
            True,
        ),
        (
            "a.rs",
            'fn f() { std::fs::write::<_, _>(path, fields.join("|")); }\n',
            True,
        ),
        (
            "a.rs",
            (
                "use std::fs::write;\n"
                'fn f() { write::<_, _>(path, fields.join("|")); }\n'
            ),
            True,
        ),
        (
            "a.rs",
            "fn f() { std::fs::read_to_string::<_>(path)?.split('|'); }\n",
            True,
        ),
        ("a.rs", "fn f() { std::fs::write::<_, _>(path, text); }\n", False),
    ],
)
def test_only_a_delimiter_in_the_data_or_separator_argument_is_flagged(
    file: str, text: str, *, flagged: bool
) -> None:
    found = FrozenList(record_lines(parse(file, text)))
    assert found == (FrozenList((text.count("\n"),)) if flagged else ())
