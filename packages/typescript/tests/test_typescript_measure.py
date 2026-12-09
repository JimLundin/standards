import json
from typing import Final
lazy from collections.abc import Mapping

import pytest
from checks.base.schema import InvalidInputError

from standards_typescript.rules.typescript_layers import Layer
from standards_typescript.rules.typescript_measure import (
    Entry,
    Failure,
    Function,
    Member,
    Reached,
    Reference,
)
from tests.texts import records

CORE: Final = "packages/core"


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
        compact({
            "character": 2,
            "kind": "interface",
            "layer": "core",
            "line": 4,
            "member": "Shape.size",
            "path": f"{CORE}/src/a.ts",
            "root": CORE,
        }),
        compact({
            "member": "Shape.size",
            "path": f"{CORE}/src/a.ts",
            "reference": f"{CORE}/src/b.ts",
        }),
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
        Member(
            Layer.CORE,
            CORE,
            f"{CORE}/src/a.ts",
            4,
            2,
            "Shape.size",
            "interface",
        ),
        Reference(f"{CORE}/src/a.ts", "Shape.size", f"{CORE}/src/b.ts"),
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
