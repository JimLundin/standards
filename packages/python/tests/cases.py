from pathlib import Path
lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import recording
from standards_testkit.catalogued import NO_RECORDS, Case, Found, Recorded
from standards_testkit.helpers import STANDARDS

CORE = "src/tally/core.py"
SHELL = "src/tally/shell.py"
HEAD = """\
from ordered.types import FrozenList, FrozenOrderedDict


def words(text: str) -> FrozenList[str]:
    return FrozenList(word.lower() for word in text.split())


def counts(text: str) -> FrozenOrderedDict[str, int]:
    found = words(text)
    return FrozenOrderedDict(
        (word, found.count(word)) for word in dict.fromkeys(found)
    )


def report(text: str) -> str:
    return "".join(f"{word} {count}\\n" for word, count in counts(text).items())
"""
THREE_DECISIONS = """\
import sys

from tally.core import report


def main() -> None:
    text = sys.stdin.read()
    if text.startswith("a"):
        if text.endswith("b"):
            if "c" in text:
                _ = sys.stdout.write(report(text))
"""
TWO_DECISIONS = """\
import sys

from tally.core import report


def main() -> None:
    text = sys.stdin.read()
    if text.startswith("a"):
        if text.endswith("b"):
            _ = sys.stdout.write(report(text))
"""
MUTABLE_PARAMETER = """


def longest(found: list[str]) -> str:
    return max(found, key=len)
"""
IMMUTABLE_PARAMETER = """


def longest(found: FrozenList[str]) -> str:
    return max(found, key=len)
"""
EFFECT_IMPORT = """\
import os

"""
WRAPPER = """


def tallied(text: str) -> FrozenOrderedDict[str, int]:
    return counts(text)
"""
RANGE_LEN = """


def numbered(text: str) -> FrozenList[str]:
    found = words(text)
    lines = FrozenList()
    for index in range(len(found)):
        lines += (f"{index} {found[index]}",)
    return lines
"""
ENUMERATED = """


def numbered(text: str) -> FrozenList[str]:
    return FrozenList(
        f"{index} {word}" for index, word in enumerate(words(text))
    )
"""
CLOCK = """
from datetime import datetime


def stamped() -> str:
    return datetime.now().isoformat()
"""
UNCALLED = """


def longest(text: str) -> str:
    return max(words(text), key=len)
"""
CALLED = """\
import sys

from tally.core import longest, report


def main() -> None:
    text = sys.stdin.read()
    _ = sys.stdout.write(report(text) + longest(text))
"""
UNUSED_IMPORT = """\
import sys

"""
COMMENTED = """\
# counts words

"""
DELIMITED_READ = """\
from pathlib import Path

"""
SPLIT_READ = """


def fields(path: Path) -> FrozenList[str]:
    return FrozenList(path.read_text().split(","))
"""
LINES_READ = """


def fields(path: Path) -> FrozenList[str]:
    return FrozenList(path.read_text().splitlines())
"""
SCRIPT = "run.py"
SHEBANG = """\
#!/usr/bin/env python3
"""
SHELL_FILE = "build.sh"
ECHO = """\
echo built
"""
YAML_FILE = "config.yml"
SETTING = """\
name: tally
"""
PARTS = "checks.toml"
TESTS = ("tests/conftest.py", "tests/test_core.py")
SOURCES_PART = """\
[[part]]
language = "python"
path = "src"
"""
PROJECT_PART = """\
[[part]]
language = "python"
path = "."
"""
WORKFLOW = ".github/workflows/ci.yml"
TWO_COMMANDS = """\
on: push
permissions: {}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo a; echo b
"""
ONE_COMMAND = """\
on: push
permissions: {}
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: uv run --locked python -m pytest
"""
PYPROJECT = "pyproject.toml"
PROFILE = "--hypothesis-profile=fast"
ADDOPTS = f"drift:tool.pytest.addopts:{PROFILE}"


def without_profile() -> str:
    text = (STANDARDS / "python/examples/tally" / PYPROJECT).read_text()
    return text.replace(f'"{PROFILE}", ', "")


RECORDED = Path(__file__).parent / "recorded"
NOTHING = Recorded("")


def case(
    rule: str,
    unit: str,
    files: Mapping[str, str],
    *findings: Found,
    recorded: Mapping[str, Recorded] = NO_RECORDS,
) -> Case:
    return Case(
        rule,
        unit,
        FrozenOrderedDict(files),
        FrozenList(findings),
        FrozenOrderedDict(recorded),
    )


CASES = FrozenList((
    case("shell", "shell", {SHELL: THREE_DECISIONS}, Found("shell", SHELL, 6)),
    case("shell", "shell", {SHELL: TWO_DECISIONS}),
    case(
        "IMM002",
        "immutability",
        {CORE: HEAD + MUTABLE_PARAMETER},
        Found("IMM002", CORE, 20),
    ),
    case("IMM002", "immutability", {CORE: HEAD + IMMUTABLE_PARAMETER}),
    case(
        "PUR001:os",
        "purity",
        {CORE: EFFECT_IMPORT + HEAD},
        Found("PUR001:os", CORE, 1),
    ),
    case("PUR001:os", "purity", {}),
    case(
        "STR001:tallied",
        "structure",
        {CORE: HEAD + WRAPPER},
        Found("STR001:tallied", CORE, 20),
    ),
    case("STR001:tallied", "structure", {CORE: HEAD + UNCALLED}),
    case(
        "slop:for-range-len",
        "slop",
        {CORE: HEAD + RANGE_LEN},
        Found("slop:for-range-len", CORE, 23),
        recorded={"ast-grep": recording(RECORDED / "range-len.ast-grep.jsonl")},
    ),
    case(
        "slop:for-range-len",
        "slop",
        {CORE: HEAD + ENUMERATED},
        recorded={"ast-grep": NOTHING},
    ),
    case(
        "slop:clock-read",
        "slop",
        {CORE: CLOCK},
        Found("slop:clock-read", CORE, 6),
        recorded={
            "ast-grep": recording(RECORDED / "clock-read.ast-grep.jsonl")
        },
    ),
    case(
        "slop:clock-read",
        "slop",
        {SHELL: CLOCK},
        recorded={"ast-grep": NOTHING},
    ),
    case(
        "unused", "unused", {CORE: HEAD + UNCALLED}, Found("unused", CORE, 20)
    ),
    case("unused", "unused", {CORE: HEAD + UNCALLED, SHELL: CALLED}),
    case(
        "F401",
        "lint",
        {CORE: UNUSED_IMPORT + HEAD},
        Found("F401", CORE, 1),
        recorded={"ruff": recording(RECORDED / "unused-import.ruff.json", 1)},
    ),
    case("F401", "lint", {}, recorded={"ruff": Recorded("[]")}),
    case(
        "comment",
        "exceptions",
        {CORE: COMMENTED + HEAD},
        Found("comment", CORE, 1),
    ),
    case("comment", "exceptions", {}),
    case(
        "record-format",
        "exceptions",
        {CORE: DELIMITED_READ + HEAD + SPLIT_READ},
        Found("record-format", CORE, 23),
    ),
    case(
        "record-format",
        "exceptions",
        {CORE: DELIMITED_READ + HEAD + LINES_READ},
    ),
    case("mode", "mode", {SCRIPT: SHEBANG}, Found("mode", SCRIPT)),
    case("mode", "mode", {}),
    case(
        "shell-script",
        "mode",
        {SHELL_FILE: ECHO},
        Found("shell-script", SHELL_FILE),
    ),
    case("shell-script", "mode", {}),
    case(
        "yaml-config",
        "mode",
        {YAML_FILE: SETTING},
        Found("yaml-config", YAML_FILE),
    ),
    case("yaml-config", "mode", {WORKFLOW: ONE_COMMAND}),
    case(
        "parts",
        "parts",
        {PARTS: SOURCES_PART},
        *(Found("parts", path) for path in TESTS),
    ),
    case("parts", "parts", {PARTS: PROJECT_PART}),
    case(
        "workflows/run",
        "workflows",
        {WORKFLOW: TWO_COMMANDS},
        Found("workflows/run", WORKFLOW),
        recorded={"actionlint": NOTHING},
    ),
    case(
        "workflows/run",
        "workflows",
        {WORKFLOW: ONE_COMMAND},
        recorded={"actionlint": NOTHING},
    ),
    case(
        ADDOPTS,
        "exceptions",
        {PYPROJECT: without_profile()},
        Found(ADDOPTS, PYPROJECT),
    ),
    case(ADDOPTS, "exceptions", {}),
))
