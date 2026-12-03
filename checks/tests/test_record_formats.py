import pytest
from ordered.types import FrozenList

from checks.base.comments import parse
from checks.rules.repository.policy import Policy
from checks.rules.repository.record_formats import lines
from tests.helpers import entry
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


def test_policy_honors_path_scoped_format_exception() -> None:
    source = "path.write_text(','.join(columns))\n"
    outcome = run(
        Policy(
            "python", "/standards", FrozenList(("external.py", "internal.py"))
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
