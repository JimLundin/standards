from pathlib import Path
lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.catalogued import Case, Found
from standards_testkit.recordings import recorded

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
RESEARCH = "docs/research/engines.md"
FINDINGS = """\
# Engines

Findings that belong in a research issue.
"""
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
TALLY = """\
[project]
name = "tally"
version = "0.1.0"
requires-python = ">=3.15"
dependencies = ["ordered"]

[build-system]
requires = ["uv_build>=0.13,<0.14"]
build-backend = "uv_build"

[dependency-groups]
dev = [
    "ruff", "basedpyright", "vulture", "import-linter",
    "pytest", "coverage", "hypothesis",
    "mutmut; sys_platform != 'win32'",
]

[tool.uv]
required-version = ">=0.13"

[tool.importlinter]
root_package = "tally"

[[tool.importlinter.contracts]]
name = "the shell is above the core"
type = "layers"
containers = ["tally"]
layers = ["(__main__)", "shell", "core"]
exhaustive = true

[tool.pytest]
strict = true
testpaths = ["tests"]
addopts = ["--hypothesis-profile=fast", "-m", "not slow"]
markers = ["slow: runs only in the full profile"]

[tool.mutmut]
source_paths = ["src/"]
pytest_add_cli_args = ["--hypothesis-profile=mutation"]
"""
TALLY_SHELL = """\
import sys

from tally.core import report


def main() -> None:
    _ = sys.stdout.write(report(sys.stdin.read()))
"""
CONFTEST = """\
from hypothesis import settings

settings.register_profile("fast", max_examples=10)
settings.register_profile("full", max_examples=1000)
settings.register_profile(
    "mutation", max_examples=10, deadline=None, derandomize=True
)
"""
PROFILE = "--hypothesis-profile=fast"
ADDOPTS = f"drift:tool.pytest.addopts:{PROFILE}"


EXAMPLE = FrozenOrderedDict({
    PYPROJECT: TALLY,
    "src/tally/__init__.py": "",
    "src/tally/__main__.py": "from tally.shell import main\n\nmain()\n",
    CORE: HEAD,
    SHELL: TALLY_SHELL,
    "tests/conftest.py": CONFTEST,
    "tests/test_core.py": "",
})


def without_profile() -> str:
    return TALLY.replace(f'"{PROFILE}", ', "")


RECORDED = Path(__file__).parent / "recorded"
SCANS = FrozenList(("ast-grep-0.jsonl", "ast-grep-1.jsonl"))


def case(
    rule: str,
    unit: str,
    files: Mapping[str, str],
    *findings: Found,
    record: str = "",
) -> Case:
    return Case(
        rule,
        unit,
        FrozenOrderedDict(files),
        FrozenList(findings),
        recorded(RECORDED, record),
        record,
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
        "for-range-len",
        "rules",
        {CORE: HEAD + RANGE_LEN},
        Found("for-range-len", CORE, 23),
        record="range-len",
    ),
    case(
        "for-range-len", "rules", {CORE: HEAD + ENUMERATED}, record="enumerated"
    ),
    case(
        "clock-read",
        "rules",
        {CORE: CLOCK},
        Found("clock-read", CORE, 6),
        record="clock-read",
    ),
    case("clock-read", "rules", {SHELL: CLOCK}, record="clock-read-shell"),
    case(
        "unused", "unused", {CORE: HEAD + UNCALLED}, Found("unused", CORE, 20)
    ),
    case("unused", "unused", {CORE: HEAD + UNCALLED, SHELL: CALLED}),
    case(
        "F401",
        "lint",
        {CORE: UNUSED_IMPORT + HEAD},
        Found("F401", CORE, 1),
        record="unused-import",
    ),
    case("F401", "lint", {}, record="no-unused-import"),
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
        "markdown",
        "markdown",
        {RESEARCH: FINDINGS},
        Found("markdown", RESEARCH),
    ),
    case("markdown", "markdown", {"README.md": FINDINGS}),
    case(
        "workflows/run",
        "workflows",
        {WORKFLOW: TWO_COMMANDS},
        Found("workflows/run", WORKFLOW),
        record="two-commands",
    ),
    case(
        "workflows/run",
        "workflows",
        {WORKFLOW: ONE_COMMAND},
        record="one-command",
    ),
    case(
        ADDOPTS,
        "exceptions",
        {PYPROJECT: without_profile()},
        Found(ADDOPTS, PYPROJECT),
    ),
    case(ADDOPTS, "exceptions", {}),
))
