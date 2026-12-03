import json
lazy from collections.abc import Mapping

import pytest
from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.typescript_layers import Layer
from checks.core.typescript_measure import (
    Entry,
    Failure,
    Function,
    Reached,
    Record,
    wanted,
)
from checks.core.typescript_measure import records as measured
from checks.core.values import InvalidInputError
from checks.schemas import decoded

CORE = "packages/core"


def records(text: str) -> FrozenList[Record]:
    return measured(text, decoded(wanted(text), FrozenOrderedDict()))


def compact(record: Mapping[str, object]) -> str:
    return json.dumps(record, separators=(",", ":"))


def test_each_kind_of_record_is_read_once_into_its_type() -> None:
    function = compact({
        "decisions": 3,
        "function": "View",
        "layer": "ui",
        "line": 2,
        "path": "packages/ui/src/view.tsx",
        "root": "packages/ui",
    })
    text = "\n".join((
        compact({
            "entry": "runMain",
            "layer": "shell",
            "line": 5,
            "path": "packages/shell/main.ts",
            "root": "packages/shell",
        }),
        function,
        compact({
            "api": "reaches `Promise`",
            "export": "promised",
            "layer": "core",
            "line": 3,
            "path": f"{CORE}/src/a.ts",
            "root": CORE,
        }),
        compact({
            "error": "not in the project",
            "layer": "core",
            "path": f"{CORE}/src/gone.ts",
            "root": CORE,
        }),
        function,
    ))
    assert records(text) == (
        Entry(
            Layer.SHELL,
            "packages/shell",
            "packages/shell/main.ts",
            5,
            "runMain",
        ),
        Function(
            Layer.UI, "packages/ui", "packages/ui/src/view.tsx", 2, "View", 3
        ),
        Reached(
            Layer.CORE,
            CORE,
            f"{CORE}/src/a.ts",
            3,
            "promised",
            "reaches `Promise`",
        ),
        Failure(Layer.CORE, CORE, f"{CORE}/src/gone.ts", "not in the project"),
    )


def test_blank_lines_and_warnings_have_no_measurements() -> None:
    assert records("\nwarning: something\n\n") == ()
    assert records("") == ()


@pytest.mark.parametrize(
    "record",
    [
        "{",
        compact({
            "decisions": "2",
            "function": "f",
            "layer": "core",
            "line": 1,
            "path": f"{CORE}/src/a.ts",
            "root": CORE,
        }),
        compact({
            "decisions": 2,
            "function": "f",
            "layer": "Core",
            "line": 1,
            "path": f"{CORE}/src/a.ts",
            "root": CORE,
        }),
        compact({
            "entry": "runMain",
            "decisions": 2,
            "function": "f",
            "layer": "shell",
            "line": 1,
            "path": "packages/shell/main.ts",
            "root": "packages/shell",
        }),
    ],
)
def test_a_malformed_record_fails_with_its_line_number(record: str) -> None:
    with pytest.raises(InvalidInputError, match="typescript-measure line 2"):
        _ = records(f"warning: something\n{record}\n")
