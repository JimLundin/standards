from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.values import required
from standards_runtime.ordered import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import entry, load
lazy from checks.base.values import Outcome

from standards_python.rules.immutability import run

MUTABLE: Final = (
    "in a parameter or field; fix: use Sequence, Mapping, an Ordered type from "
    "standards_runtime.ordered, or FrozenList, FrozenOrderedSet or FrozenOrderedDict"
)
UNORDERED: Final = (
    "promises no order; fix: use OrderedSet or OrderedCollection from standards_runtime.ordered, or "
    "Container for membership only"
)
HASHED: Final = "iterates in hash order, which changes per process; fix: use FrozenOrderedSet"


def checked(paths: Sequence[str], texts: Mapping[str, str]) -> Outcome:
    return run(
        FrozenOrderedDict((path, required(texts, key=path)) for path in paths),
        exceptions=load(texts.get("exceptions.toml")),
    )


def findings(source: str, exceptions: str | None = None) -> FrozenList[str]:
    texts = FrozenOrderedDict({
        "m.py": source,
        **({"exceptions.toml": exceptions} if exceptions is not None else {}),
    })
    outcome = checked(("m.py",), texts)
    assert_lines_name_the_fix(
        FrozenList(
            line for line in outcome.lines[:-1] if line.startswith("m.py:")
        )
    )
    return FrozenList(line.removeprefix("m.py:") for line in outcome.lines[:-1])


def test_clean_file() -> None:
    outcome = checked(("m.py",), FrozenOrderedDict({"m.py": "x = (1, 2)\n"}))
    assert FrozenList(outcome.lines) == ("All checks passed",)
    assert outcome.status == 0


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("@dataclass\nclass A:\n    pass\n", "1:2: IMM001"),
        ("@dataclasses.dataclass()\nclass A:\n    pass\n", "1:2: IMM001"),
        ("@dataclass(frozen=False)\nclass A:\n    pass\n", "1:2: IMM001"),
        ("@dataclass(slots=True)\nclass A:\n    pass\n", "1:2: IMM001"),
        ('@dataclass(frozen="yes")\nclass A:\n    pass\n', "1:2: IMM001"),
    ],
)
def test_unfrozen_dataclasses(source: str, expected: str) -> None:
    assert findings(source) == (
        f"{expected} dataclass is not frozen=True; fix: pass `frozen=True` to it",
    )


@pytest.mark.parametrize(
    "source",
    [
        "@dataclass(frozen=True)\nclass A:\n    pass\n",
        "@dataclass(slots=True, frozen=True)\nclass A:\n    pass\n",
        "@other\nclass A:\n    pass\n",
        "@obj.method\nclass A:\n    pass\n",
        "@factory().method\nclass A:\n    pass\n",
    ],
)
def test_frozen_or_other_decorators(source: str) -> None:
    assert findings(source) == ()


@pytest.mark.parametrize(
    ("source", "name", "column"),
    [
        ("def f(x: list[int]) -> None: ...\n", "list", 10),
        ("def f(*, x: dict[str, int]) -> None: ...\n", "dict", 13),
        ("def f(x, /, y: bytearray) -> None: ...\n", "bytearray", 16),
        ("def f(*x: typing.List[int]) -> None: ...\n", "List", 11),
        ("def f(**x: Deque[int]) -> None: ...\n", "Deque", 12),
        ("async def f(x: MutableMapping) -> None: ...\n", "MutableMapping", 16),
        ("class A:\n    x: Counter[str]\n", "Counter", 8),
        ("def f(x: Sequence[defaultdict]) -> None: ...\n", "defaultdict", 19),
    ],
)
def test_mutable_annotations(source: str, name: str, column: int) -> None:
    line = source.count("\n", 0, source.index(name)) + 1
    finding, *_ = findings(source)
    assert finding == f"{line}:{column}: IMM002 mutable type `{name}` {MUTABLE}"


def test_mutable_annotation_reports_the_first_mutable_type_only() -> None:
    assert findings("def f(x: list[dict[str, int]]) -> None: ...\n") == (
        f"1:10: IMM002 mutable type `list` {MUTABLE}",
    )


def test_mutable_annotations_skip_returns_and_locals() -> None:
    source = "def f() -> list[int]:\n    x: list[int] = []\n    return x\n"
    assert findings(source) == ()


@pytest.mark.parametrize(
    "source",
    [
        "X = []\n",
        "X = {}\n",
        "X = [a for a in b]\n",
        "X = {a: b for a in c}\n",
        "X = list(y)\n",
        "X = dict()\n",
        "X: bytearray = bytearray()\n",
    ],
)
def test_mutable_globals(source: str) -> None:
    finding, *_ = findings(source)
    assert finding.startswith("1:1: IMM003 mutable module-level value")


def test_mutable_global_message() -> None:
    assert findings("X = []\n") == (
        "1:1: IMM003 mutable module-level value; fix: use a tuple, FrozenList or FrozenOrderedDict",
    )


@pytest.mark.parametrize(
    "source",
    [
        "X = (1,)\n",
        "X = f()\n",
        "X = obj.list()\n",
        "def f():\n    x = []\n",
        "X: int\n",
    ],
)
def test_immutable_globals(source: str) -> None:
    assert findings(source) == ()


@pytest.mark.parametrize(
    ("source", "built"),
    [
        ("x = {1, 2}\n", "a set literal"),
        ("x = {a for a in b}\n", "a set comprehension"),
        ("x = set(y)\n", "`set()`"),
        ("x = frozenset()\n", "`frozenset()`"),
    ],
)
def test_hash_ordered_sets(source: str, built: str) -> None:
    assert findings(source) == (f"1:5: IMM004 {built} {HASHED}",)


@pytest.mark.parametrize(
    "source",
    [
        "ok = x in {1, 2}\n",
        "ok = x not in {1, 2}\n",
        "ok = a < b in {1}\n",
        "x = obj.set()\n",
        "x = FrozenOrderedSet((1,))\n",
    ],
)
def test_membership_sets_and_other_calls(source: str) -> None:
    assert findings(source) == ()


def test_a_set_on_the_left_of_in_still_counts() -> None:
    assert findings("ok = {1} in x\n") == (
        f"1:6: IMM004 a set literal {HASHED}",
    )


def test_a_set_compared_by_equality_still_counts() -> None:
    assert findings("ok = x == {1}\n") == (
        f"1:11: IMM004 a set literal {HASHED}",
    )


@pytest.mark.parametrize(
    ("source", "name", "column"),
    [
        ("def f(x: set[int]) -> None: ...\n", "set", 10),
        ("def f(x) -> frozenset[int]: ...\n", "frozenset", 13),
        ("x: AbstractSet[int] = y\n", "AbstractSet", 4),
        ("type X = typing.FrozenSet[int]\n", "FrozenSet", 10),
        ("def f[T: Collection[int]](x: T) -> T: ...\n", "Collection", 10),
        ("def f(x: 'Set[int]') -> None: ...\n", "Set", 10),
    ],
)
def test_unordered_annotations(source: str, name: str, column: int) -> None:
    assert f"1:{column}: IMM005 `{name}` {UNORDERED}" in findings(source)


@pytest.mark.parametrize(
    ("source", "spelled", "wanted", "column"),
    [
        (
            "def f(x: tuple[int, ...]) -> None: ...\n",
            "tuple[T, ...]",
            "FrozenList[T]",
            10,
        ),
        (
            "def f(x) -> 'frozendict[str, int]': ...\n",
            "frozendict",
            "FrozenOrderedDict[K, V]",
            13,
        ),
        (
            "x: types.MappingProxyType[str, int] = y\n",
            "MappingProxyType",
            "FrozenOrderedDict[K, V]",
            4,
        ),
    ],
)
def test_unnamed_collections(
    source: str, spelled: str, wanted: str, column: int
) -> None:
    assert findings(source) == (
        f"1:{column}: IMM006 `{spelled}` has a name in standards_runtime.ordered; fix: use {wanted}",
    )


@pytest.mark.parametrize(
    "source",
    [
        "def f(x: tuple[int, str]) -> tuple[int]: ...\n",
        "def f(x: tuple[int, int, ...]) -> None: ...\n",
        "def f(x: tuple[...]) -> None: ...\n",
        "def f(x: Thing[int, ...]) -> None: ...\n",
        "def f(x: tuple[int, None]) -> None: ...\n",
        "class A:\n    __slots__: tuple[str, ...] = ()\n",
        "def f(x: 'not valid(') -> None: ...\n",
        "def f(x: Sequence[int], y: Mapping[str, int], z: Container[int]) -> None: ...\n",
        "def f[T](x: T) -> T: ...\n",
    ],
)
def test_allowed_annotations(source: str) -> None:
    assert findings(source) == ()


def test_findings_sort_by_position() -> None:
    source = "x = {1}\n@dataclass\nclass A:\n    y: list[int]\n"
    assert FrozenList(
        code
        for _, code, _ in (line.split(maxsplit=2) for line in findings(source))
    ) == ("IMM004", "IMM001", "IMM002")


def test_an_exception_covers_its_rule_in_matching_paths() -> None:
    source = "x = {1}\n@dataclass\nclass A:\n    pass\n"
    assert findings(source, entry("*.py", rule="IMM004")) == (
        "2:2: IMM001 dataclass is not frozen=True; fix: pass `frozen=True` to it",
    )


@pytest.mark.parametrize(
    "exceptions", [entry("other.py", rule="IMM004"), "", "[[exception]\n", None]
)
def test_findings_outside_any_exception_are_reported(
    exceptions: str | None,
) -> None:
    source = "x = {1}\n@dataclass\nclass A:\n    pass\n"
    assert len(findings(source, exceptions)) == 2


def test_summary_counts_every_file() -> None:
    texts = FrozenOrderedDict({"a.py": "x = {1}\n", "b.py": "y = set()\n"})
    outcome = checked(("a.py", "b.py"), texts)
    assert FrozenList(outcome.lines) == (
        f"a.py:1:5: IMM004 a set literal {HASHED}",
        f"b.py:1:5: IMM004 `set()` {HASHED}",
        "Found 2 issues",
    )
    assert outcome.status == 1


def test_a_bad_string_annotation_does_not_hide_the_rest() -> None:
    assert findings(
        "def f(x: Mapping['bad(', frozenset[int]]) -> None: ...\n"
    ) == (f"1:26: IMM005 `frozenset` {UNORDERED}",)


def test_a_call_in_an_annotation_is_reported_once() -> None:
    assert findings(
        "def f(x: Annotated[int, MappingProxyType()]) -> None: ...\n"
    ) == (
        "1:25: IMM006 `MappingProxyType` has a name in standards_runtime.ordered; fix: use FrozenOrderedDict[K, V]",
    )


def test_syntax_errors_name_the_file() -> None:
    with pytest.raises(SyntaxError) as error:
        _ = checked(("bad.py",), FrozenOrderedDict({"bad.py": "def (:\n"}))
    assert error.value.filename == "bad.py"


def test_exception_globs_may_contain_colons() -> None:
    texts = FrozenOrderedDict({
        "c:x/m.py": "x = {1}\n",
        "exceptions.toml": entry("c:x/*.py", rule="IMM004"),
    })
    outcome = checked(("c:x/m.py",), texts)
    assert FrozenList(outcome.lines) == ("All checks passed",)


@pytest.mark.parametrize(
    ("source", "count"),
    [
        ("return {'foo': 1}['foo']", 1),
        ("return (1, 2)[-1]", 1),
        ("return [1, 2][position]", 1),
        ("return Config[key][position]", 2),
        ("data[key] = 1", 1),
        ("del data[key]", 1),
        ("data[key] += 1", 1),
    ],
)
def test_runtime_element_access(source: str, count: int) -> None:
    code = f"def read(data, position, key, Config):\n    {source}\n"
    assert sum("IMM007" in line for line in findings(code)) == count


@pytest.mark.parametrize(
    "source",
    [
        "def read(items: Sequence[int]) -> Sequence[int]:\n    return items[1:]\n",
        "from typing import cast as convert\nvalue = convert(list[int], data)\n",
        "from pkg import Box\nvalue = Box[int | tuple[str, int]]()\n",
        "from concurrent.futures import Future\nIntFuture = Future[int]\n",
        "from concurrent.futures import Future\nfrom pathlib import Path\nfuture = Future[Path]()\n",
        "from concurrent.futures import Future as Task\nfrom pathlib import Path\nfuture = Task['Path']()\n",
        "from pkg import Box\nclass Specialized(Box[int]): ...\n",
        "from pkg import Box\nfrom typing import cast as as_type\nvalue = as_type(Box[int], element)\n",
        "from typing import Sequence as Items\nalias = Items[int]\n",
        "class GenericValue[T]: ...\nvalue = GenericValue[int]()\n",
        "from enum import Enum\nclass Color(Enum):\n    RED = 1\nvalue = Color['RED']\n",
        "from re import search as find\nif match := find('a', text):\n    word = match[0]\n",
        "import re as regex\nfor match in regex.finditer('a', text):\n    word = match[0]\n",
    ],
)
def test_slice_type_parameter_and_regex_group_access(source: str) -> None:
    assert findings(source) == ()


@pytest.mark.parametrize(
    ("source", "where"),
    [
        (
            "from typing import TypedDict\nclass Row(TypedDict):\n    value: str\ndef read(row: Row):\n    return row['value']\n",
            "5:12",
        ),
        (
            "from array import array\ndef read(items: array, key: int):\n    return items[key]\n",
            "3:12",
        ),
        (
            "from typing import Sequence\ndef read(items: Sequence[str]):\n    return items[-1]\n",
            "3:12",
        ),
        (
            "from typing import cast\ndef read(data, key):\n    return cast(str, data[key])\n",
            "3:22",
        ),
        (
            "from handlers import callbacks\ndef select():\n    return callbacks['start']()\n",
            "3:12",
        ),
        (
            "from typing import cast\nfrom config import aliases\ndef select(value):\n    return cast(aliases['number'], value)\n",
            "4:17",
        ),
        (
            "from handlers import HANDLERS, KEY\ndef select():\n    return HANDLERS[KEY]()\n",
            "3:12",
        ),
        ("def read(list, key):\n    return list[key]\n", "2:12"),
        (
            "from typing import cast\ndef read(types, key, value):\n    return cast(types[key], value)\n",
            "3:17",
        ),
        (
            "def subclass(bases, key):\n    class Child(bases[key]): ...\n",
            "2:17",
        ),
    ],
)
def test_element_access_for_typed_and_shadowed_receivers(
    source: str, where: str
) -> None:
    assert findings(source) == (
        f"{where}: IMM007 raw element access; fix: use a named field, mapping lookup, iteration, or unpacking",
    )


def test_a_container_looks_up_its_own_field_in_getitem() -> None:
    source = "class Box:\n    def __getitem__(self, key):\n        return self._items[key]\n"
    assert findings(source) == ()


@pytest.mark.parametrize(
    "source",
    [
        "class Box:\n    def __getitem__(self, key):\n        return other._items[key]\n",
        "class Box:\n    def __getitem__(self, key):\n        return key[0]\n",
        "class Box:\n    def __getitem__(self, key):\n        return self.x.y[key]\n",
        "class Box:\n    def lookup(self, key):\n        return self._items[key]\n",
        "def __getitem__(self, key):\n    return self._items[key]\n",
    ],
)
def test_other_subscripts_near_getitem_are_raw_element_access(
    source: str,
) -> None:
    assert sum("IMM007" in line for line in findings(source)) == 1


def test_completed_immutability_reports_stale_exceptions() -> None:
    found = findings("value = ()\n", entry("*.py", rule="IMM003"))
    assert any("exceptions.toml (*.py, IMM003)" in line for line in found)
