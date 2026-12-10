from textwrap import dedent
from typing import Final
lazy from collections.abc import Sequence

import pytest
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from standards_python.gates.python import STANDARD_MODULES
from standards_python.rules.module_reach import module_reaches

OWN: Final = "src/housestyle/shell/names.py"
CHECKED: Final = "src/housestyle/shell/rules.py"


def reached(code: str) -> FrozenList[tuple[int, str]]:
    sources = FrozenOrderedDict({OWN: "", CHECKED: dedent(code)})
    return FrozenList(
        (finding.line, finding.message)
        for path, finding in module_reaches(sources, standard=STANDARD_MODULES)
        if path == CHECKED
    )


def told(module: str, name: str) -> str:
    return (
        f"`{module}.{name}` reaches `{name}` through its module;"
        f" fix: `from {module} import {name}`"
    )


@pytest.mark.parametrize(
    ("code", "expected"),
    FrozenList((
        (
            """
            import dataclasses


            @dataclasses.dataclass
            class Token:
                value: str
            """,
            ((5, told("dataclasses", "dataclass")),),
        ),
        (
            "import sys\n\nsys.version_info\n",
            ((3, told("sys", "version_info")),),
        ),
        (
            "import dataclasses as records\n\nrecords.fields\n",
            ((3, told("dataclasses", "fields")),),
        ),
        (
            "import housestyle.shell.names\n\nhousestyle.shell.names.CHECKERS\n",
            ((3, told("housestyle.shell.names", "CHECKERS")),),
        ),
        (
            "import dataclasses\n\ndataclasses.dataclass\ndataclasses.fields\n",
            (
                (3, told("dataclasses", "dataclass")),
                (4, told("dataclasses", "fields")),
            ),
        ),
    )),
)
def test_a_name_reached_through_a_module_is_reported_where_it_is_used(
    code: str, expected: Sequence[tuple[int, str]]
) -> None:
    assert reached(code) == expected


@pytest.mark.parametrize(
    "code",
    FrozenList((
        "from astroid import nodes\n\nNode = nodes.NodeNG\n",
        "from housestyle.shell.names import CHECKERS\n",
        "from housestyle.shell import names\n\nnames.CHECKERS\n",
        "import dataclasses\n",
        "class Invoice:\n    total = 1\n\n\nInvoice().total\n",
        "import nonexistent_distribution\n\nnonexistent_distribution.thing\n",
        (
            "import os\nimport sys\n\n\ndef current():\n    return sys.stdout,"
            " sys.stderr, sys.stdin, sys.argv, sys.path, os.environ\n"
        ),
    )),
)
def test_a_name_imported_by_itself_or_from_a_dependency_passes(
    code: str,
) -> None:
    assert reached(code) == ()
