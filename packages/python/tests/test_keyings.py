from collections.abc import Mapping
from pathlib import Path
from typing import Final

import pytest
from checks.plan.reads import Held, Keying, WholeFile
from checks.runtime.holds import Opened, claims_of, keyed, opened
from librarian.core.tree import File, RepoPath, parse_path
from librarian.shell.interfaces.library import Keys
from standards_testkit.worktrees import tracked_project, write
from std.collections import FrozenList, FrozenOrderedDict

from standards_python.languages import keyings

PYPROJECT: Final = """\
[project]
name = "sample"

[tool.ruff]
line-length = 80

[tool.ruff.format]
quote-style = "double"

[tool.ruff.lint]
select = ["E"]

[tool.ruff.lint.per-file-ignores]
"src/a.py" = ["E501"]
"src/b.py" = ["E402"]

[tool.basedpyright]
typeCheckingMode = "strict"

[tool.vulture]
min_confidence = 60
"""
EXCEPTIONS: Final = """\
names = ["kept"]

[[exception]]
path = "src/a.py"
rule = "immutability"
reason = "a"

[[exception]]
path = "src/b.py"
rule = "immutability"
reason = "b"
"""
A_SOURCE: Final = """\
import os


def f():
    return 1


def g():
    return 2
"""
B_SOURCE: Final = "def h():\n    return 3\n"
SOURCES: Final = FrozenOrderedDict({
    "pyproject.toml": PYPROJECT,
    "exceptions.toml": EXCEPTIONS,
    "src/a.py": A_SOURCE,
    "src/b.py": B_SOURCE,
})
A: Final = FrozenList(("src/a.py::<toplevel>", "src/a.py::f", "src/a.py::g"))
B: Final = FrozenList(("src/b.py::<toplevel>", "src/b.py::h"))


def file_at(keys: Keys, text: str) -> File:
    path = parse_path(text)
    assert isinstance(path, RepoPath)
    found = keys.tree.file(path)
    assert isinstance(found, File)
    return found


def subject_name(subject: object) -> str:
    match subject:
        case Held(symbol=symbol):
            return str(symbol.id)
        case WholeFile(file=file):
            return str(file.path)
        case _:
            return repr(subject)


def keys_of(library: Opened, *, keying: Keying) -> FrozenOrderedDict[str, str]:
    files = FrozenList(
        file_at(library.keys, path) for path in ("src/a.py", "src/b.py")
    )
    found = keyed(
        claims_of(
            keying,
            check="python check",
            library=library,
            files=files,
            pins=FrozenOrderedDict(),
        ),
        keys=library.keys,
    )
    return FrozenOrderedDict(
        (subject_name(each.unit.subject), each.key) for each in found
    )


def changed(
    keying: Keying, *, root: Path, edits: Mapping[str, str]
) -> FrozenList[str]:
    first = opened(root, root=root)
    assert isinstance(first, Opened)
    before = keys_of(first, keying=keying)
    write(root, files=edits)
    fresh = first.keys.refreshed()
    assert isinstance(fresh, Keys)
    after = keys_of(Opened(keys=fresh, part=first.part), keying=keying)
    assert before.keys() == after.keys()
    return FrozenList(
        sorted(name for name, old in before.items() if after[name] != old)
    )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tracked_project(tmp_path, files=SOURCES)


def edited(path: str, *, old: str, new: str) -> FrozenOrderedDict[str, str]:
    text = SOURCES[path]
    assert old in text
    return FrozenOrderedDict({path: text.replace(old, new)})


def test_a_format_key_follows_its_file_and_the_format_settings(
    root: Path,
) -> None:
    assert changed(
        keyings.FORMAT,
        root=root,
        edits=edited("src/a.py", old="return 1", new="return 10"),
    ) == ("src/a.py",)
    assert (
        changed(
            keyings.FORMAT,
            root=root,
            edits=edited("pyproject.toml", old='["E"]', new='["E", "F"]'),
        )
        == ()
    )
    assert changed(
        keyings.FORMAT,
        root=root,
        edits=edited("pyproject.toml", old="80", new="90"),
    ) == ("src/a.py", "src/b.py")


def test_a_lint_key_follows_its_body_and_its_module_imports(root: Path) -> None:
    assert changed(
        keyings.LINT,
        root=root,
        edits=edited("src/a.py", old="return 2", new="return 20"),
    ) == ("src/a.py::g",)
    assert (
        changed(
            keyings.LINT,
            root=root,
            edits=edited("src/a.py", old="import os", new="import sys"),
        )
        == A
    )


def test_lint_keys_skip_format_settings_and_other_files_ignores(
    root: Path,
) -> None:
    assert (
        changed(
            keyings.LINT,
            root=root,
            edits=edited("pyproject.toml", old='"double"', new='"single"'),
        )
        == ()
    )
    assert (
        changed(
            keyings.LINT,
            root=root,
            edits=edited("pyproject.toml", old='["E402"]', new='["E731"]'),
        )
        == B
    )


def test_an_exception_entry_reaches_only_the_file_it_names(root: Path) -> None:
    assert (
        changed(
            keyings.SOURCED,
            root=root,
            edits=edited(
                "exceptions.toml", old='reason = "b"', new='reason = "c"'
            ),
        )
        == B
    )


def test_the_pure_list_reaches_purity_but_not_structure(root: Path) -> None:
    edits = edited(
        "pyproject.toml",
        old="[tool.vulture]",
        new='[tool.standards]\npure = ["a"]\n\n[tool.vulture]',
    )
    assert changed(keyings.PURITY, root=root, edits=edits) == (*A, *B)
    assert changed(keyings.SOURCED, root=root, edits=edits) == ()


def test_type_settings_reach_types_but_not_lint(root: Path) -> None:
    edits = edited("pyproject.toml", old='"strict"', new='"standard"')
    assert changed(keyings.TYPES, root=root, edits=edits) == (*A, *B)
    assert changed(keyings.LINT, root=root, edits=edits) == ()


def test_unused_keys_follow_vulture_settings_and_kept_names(root: Path) -> None:
    assert changed(
        keyings.UNUSED,
        root=root,
        edits=edited("pyproject.toml", old="= 60", new="= 80"),
    ) == (*A, *B)
    assert changed(
        keyings.UNUSED,
        root=root,
        edits=edited("exceptions.toml", old='["kept"]', new='["other"]'),
    ) == (*A, *B)


def test_a_new_caller_reaches_the_unused_key_of_what_it_calls(
    root: Path,
) -> None:
    calling = A_SOURCE.replace("return 2", "return h()")
    assert changed(
        keyings.UNUSED,
        root=root,
        edits=FrozenOrderedDict({"src/a.py": f"from b import h\n{calling}"}),
    ) == ("src/a.py::<toplevel>", "src/a.py::g", "src/b.py::h")
