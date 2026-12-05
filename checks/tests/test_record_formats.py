import pytest
from ordered.types import FrozenList
from standards_python.rules.drift import PYTHON
from standards_testkit.helpers import entry

from checks.base.comments import parse
from checks.rules.repository.policy import Policy
from checks.rules.repository.record_formats import lines
from tests.texts import policy_run as run


@pytest.mark.parametrize(
    ("file", "text", "expected"),
    [
        (
            "data.py",
            """
path.write_text('|'.join(fields))
path.read_text().strip().split(sep='|')
print('|'.join(fields))
result.stdout.split('|')
""",
            FrozenList((2, 3)),
        ),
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
        ),
        (
            "data.ts",
            """
import * as disk from "node:fs";
import {readFile as read, writeFile, type readFileSync} from "node:fs/promises";
const fs = fake;
await disk.promises.writeFile(path, fields.join("|"));
(await read(path, "utf8")).trim().split("|");
await writeFile(path, fields.join("|"));
fs.writeFile(path, fields.join("|"));
readFileSync(path).split("|");
console.log(fields.join("|"));
result.stdout.split("|");
""",
            FrozenList((5, 6, 7)),
        ),
    ],
)
def test_only_flags_delimiters_at_file_io(
    file: str, text: str, expected: FrozenList[int]
) -> None:
    assert FrozenList(lines(parse(file, text))) == expected


@pytest.mark.parametrize(
    ("file", "text", "flagged"),
    [
        ("a.py", "path.write_text(data='|'.join(fields))\n", True),
        ("a.py", "path.write_text(data=text)\n", False),
        ("a.py", "path.write_text(sep.join(fields))\n", False),
        ("a.py", "path.write_text('|'.upper())\n", False),
        ("a.py", "path.write_text(text, '|'.join(fields))\n", False),
        ("a.py", "path.read_text().split('|')\n", True),
        ("a.py", "path.read_text().split(sep, '|')\n", False),
        ("a.py", "path.read_text().split(sep=other)\n", False),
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
        (
            "a.ts",
            (
                'import {readFileSync as read} from "fs";\n'
                'read(path, "utf8")!.split("|");\n'
            ),
            True,
        ),
        (
            "a.ts",
            (
                'import disk from "node:fs";\n'
                'disk.writeFileSync(path, fields.join("|"));\n'
            ),
            True,
        ),
        (
            "a.ts",
            (
                'import type disk from "node:fs";\n'
                'disk.writeFileSync(path, fields.join("|"));\n'
            ),
            False,
        ),
        (
            "a.ts",
            (
                'import {type readFile as read} from "node:fs/promises";\n'
                'read(path).split("|");\n'
            ),
            False,
        ),
        (
            "a.ts",
            (
                'import disk from "other";\n'
                'disk.writeFileSync(path, fields.join("|"));\n'
            ),
            False,
        ),
        (
            "a.ts",
            (
                'import {readFileSync as read} from "fs";\n'
                'read(path).split(other, "|");\n'
                "read(path).split(a|b);\n"
                'read(path).indexOf("|");\n'
            ),
            False,
        ),
        (
            "a.ts",
            (
                'import {writeFileSync as write} from "fs";\n'
                'write(path, text, fields.join("|"));\n'
            ),
            False,
        ),
    ],
)
def test_only_a_delimiter_in_the_data_or_separator_argument_is_flagged(
    file: str, text: str, *, flagged: bool
) -> None:
    found = FrozenList(lines(parse(file, text)))
    assert found == (FrozenList((text.count("\n"),)) if flagged else ())


def test_policy_honors_path_scoped_format_exception() -> None:
    source = "path.write_text(','.join(columns))\n"
    outcome = run(
        Policy(
            PYTHON, "/standards", FrozenList(("external.py", "internal.py"))
        ),
        {
            "exceptions.toml": entry(
                "external.py",
                "record-format",
                "vendor requires delimited input",
            ),
            "external.py": source,
            "internal.py": source,
        },
    )
    assert outcome.status == 1
    assert outcome.lines == (
        (
            "internal.py:1: [record-format] handwritten delimited file record;"
            " fix: use a codec with a declared record type"
        ),
        "Found 1 issues",
    )
