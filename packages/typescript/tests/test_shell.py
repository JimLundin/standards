import json
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.rules.repository.shell import (
    Failure,
    Function,
    Role,
    functions,
    manifest_run,
    manifest_share_run,
)
from standards_testkit.helpers import entry, load
lazy from ordered.types import FrozenList

from standards_typescript.rules.shell import PACKAGE, TYPESCRIPT_MEASURE
from tests.texts import typescript_records, typescript_run, typescript_share_run

MOVE: Final = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)


def compact(record: Mapping[str, object]) -> str:
    return json.dumps(record, separators=(",", ":"))


def test_typescript_function_and_error_records_are_read() -> None:
    lines = (
        compact({
            "entry": "runMain",
            "layer": "shell",
            "line": 5,
            "path": "packages/shell/main.ts",
            "root": "packages/shell",
        }),
        compact({
            "decisions": 3,
            "function": "View",
            "layer": "ui",
            "line": 2,
            "path": "packages/ui/src/view.tsx",
            "root": "packages/ui",
        }),
        compact({
            "error": "not in the project",
            "layer": "shell",
            "path": "packages/shell/src/gone.ts",
            "root": "packages/shell",
        }),
    )
    assert typescript_records("\n".join(lines)) == (
        Function(
            "packages/ui/src/view.tsx",
            2,
            "View",
            3,
            in_shell=True,
            role=Role.COMPONENT,
        ),
        Failure(
            "packages/shell/src/gone.ts",
            "not in the project",
            TYPESCRIPT_MEASURE,
        ),
    )


def test_a_typescript_api_record_is_not_a_function() -> None:
    lines = (
        compact({
            "api": "reaches `Promise`",
            "export": "promised",
            "layer": "core",
            "line": 3,
            "path": "packages/core/src/a.ts",
            "root": "packages/core",
        }),
        typescript("core", "packages/core/src/a.ts", 3, 0),
    )
    assert typescript_records("\n".join(lines)) == (
        Function(
            "packages/core/src/a.ts",
            3,
            "f3",
            0,
            in_shell=False,
            role=Role.SHELL_FUNCTION,
        ),
    )


def typescript(layer: str, path: str, line: int, decisions: int) -> str:
    root, _, _ = path.partition("/src/")
    return compact({
        "decisions": decisions,
        "function": f"f{line}",
        "layer": layer,
        "line": line,
        "path": path,
        "root": root,
    })


def typescript_outcome(
    *lines: str, exceptions: str | None = None
) -> tuple[FrozenList[str], int]:
    result = typescript_run("\n".join(lines), load(exceptions))
    return result.lines, result.status


def typescript_shared(
    *lines: str, exceptions: str | None = None
) -> tuple[FrozenList[str], int]:
    result = typescript_share_run("\n".join(lines), load(exceptions))
    return result.lines, result.status


def test_typescript_shell_and_ui_records_are_the_shell() -> None:
    lines = (
        typescript("shell", "packages/io/src/main.ts", 1, 1),
        typescript("ui", "packages/app/src/view.tsx", 2, 1),
        typescript("core", "packages/model/src/index.ts", 3, 1),
    )
    assert [
        item.in_shell
        for item in functions(typescript_records("\n".join(lines)))
    ] == [True, True, False]


def test_a_typescript_shell_exception_lifts_the_function_limit_for_its_file() -> (
    None
):
    lines, status = typescript_outcome(
        typescript("ui", "packages/ui/src/view.tsx", 7, 3),
        typescript("shell", "packages/shell/src/cli.ts", 9, 3),
        typescript("core", "packages/core/src/index.ts", 1, 3),
        exceptions=entry("packages/ui/src/view.tsx", "shell"),
    )
    assert lines == (
        f"packages/shell/src/cli.ts:9: the shell function `f9` makes 3 decisions (limit 2){MOVE}",
        "Found 1 issues",
    )
    assert status == 1


def test_a_thick_component_is_named_a_component() -> None:
    assert typescript_outcome(
        typescript("ui", "packages/ui/src/view.tsx", 7, 3)
    ) == (
        (
            f"packages/ui/src/view.tsx:7: the component `f7` makes 3 decisions (limit 2){MOVE}",
            "Found 1 issues",
        ),
        1,
    )


def test_a_shell_exception_on_package_json_lifts_the_typescript_share() -> None:
    lines = tuple(
        typescript("ui", "packages/ui/src/view.tsx", line, 2)
        for line in range(10)
    )
    _, status = typescript_shared(*lines)
    _, cargo_status = typescript_shared(
        *lines, exceptions=entry("Cargo.toml", "shell")
    )
    assert status == cargo_status == 1
    assert typescript_shared(
        *lines, exceptions=entry("package.json", "shell")
    ) == (("shell makes 20 of 20 decisions",), 0)


def test_an_unmeasured_typescript_file_names_the_typescript_fix() -> None:
    unread = compact({
        "layer": "shell",
        "root": ".",
        "path": "missing.ts",
        "error": "not in the project",
    })
    lines, status = typescript_outcome(unread)
    assert lines == (
        "missing.ts: cannot be measured: not in the project; fix: make the file part of the TypeScript project so typescript-measure measures it, or, if it can't apply, a `shell` exception with its reason",
        "Found 1 issues",
    )
    assert status == 1


def test_an_excessive_share_keeps_typescript_function_exceptions_live() -> None:
    ts_thick = tuple(
        typescript("shell", "packages/io/src/main.ts", line, 3)
        for line in range(7)
    )
    excepted = entry("packages/io/src/main.ts", "shell")
    _, ts_status = typescript_outcome(*ts_thick, exceptions=excepted)
    assert ts_status == 0


def test_an_unmeasured_file_keeps_its_typescript_exception_live() -> None:
    unread = compact({
        "layer": "shell",
        "root": ".",
        "path": "missing.ts",
        "error": "not in the project",
    })
    excepted = entry("missing.ts", "shell")
    assert typescript_outcome(unread, exceptions=excepted) == (("no shell",), 0)


CASES: Final = (
    ((2, 0), (8,)),
    ((3, 2, 3), (9,)),
    ((2, 2, 2), (15,)),
    ((1,) * 5, (15,)),
    ((1,) * 6, (14,)),
    ((1,) * 6, (13,)),
    ((), (4,)),
)


@pytest.mark.parametrize(("shell_counts", "core_counts"), CASES)
def test_typescript_records_get_the_verdicts_of_the_core_shell_rule(
    shell_counts: Sequence[int], core_counts: Sequence[int]
) -> None:
    layers = tuple(
        "ui" if line % 2 else "shell" for line in range(len(shell_counts))
    )
    typescript_lines = (
        *(
            typescript(layer, f"packages/{layer}/src/s{line}.rs", line, n)
            for (line, n), layer in zip(
                enumerate(shell_counts), layers, strict=True
            )
        ),
        *(
            typescript("core", "packages/core/src/lib.rs", line, n)
            for line, n in enumerate(core_counts)
        ),
    )
    items = (
        *(
            Function(
                f"packages/{layer}/src/s{line}.rs",
                line,
                f"f{line}",
                n,
                in_shell=True,
                role=Role.COMPONENT if layer == "ui" else Role.SHELL_FUNCTION,
            )
            for (line, n), layer in zip(
                enumerate(shell_counts), layers, strict=True
            )
        ),
        *(
            Function(
                "packages/core/src/lib.rs",
                line,
                f"f{line}",
                n,
                in_shell=False,
                role=Role.SHELL_FUNCTION,
            )
            for line, n in enumerate(core_counts)
        ),
    )
    expected = manifest_run(items, load(None), PACKAGE)
    assert typescript_outcome(*typescript_lines) == (
        expected.lines,
        expected.status,
    )
    expected_share = manifest_share_run(items, load(None), PACKAGE)
    assert typescript_shared(*typescript_lines) == (
        expected_share.lines,
        expected_share.status,
    )
