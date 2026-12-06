import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList
from standards_rust.rules.shell import run, share_run
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import decode_json, entry, load
from standards_typescript.rules.shell import TYPESCRIPT_MEASURE

from checks.base.values import Finding as Reported
from checks.rules.repository.rust_shell import (
    Failure,
    Function,
    Role,
    functions,
    manifest_run,
    manifest_share_run,
)
from tests.texts import (
    exclusions,
    measured_of,
    typescript_records,
    typescript_run,
    typescript_share_run,
)

MOVE = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)
ROOT = "C:\\work"


def target(path: str, *kinds: str) -> Mapping[str, object]:
    return {"kind": list(kinds), "src_path": f"{ROOT}\\{path}"}


def package(
    name: str, *items: Mapping[str, object], layer: str | None = None
) -> Mapping[str, object]:
    return {
        "name": name,
        "targets": list(items),
        "metadata": {"standards": {"layer": layer}}
        if layer is not None
        else None,
    }


APP = package(
    "app",
    target("src/main.rs", "bin"),
    target("src/lib.rs", "lib"),
    target("tests/it.rs", "test"),
    target("build.rs", "custom-build"),
)
IO = package("io", target("io/src/lib.rs", "rlib"), layer="shell")
METADATA = json.dumps({"workspace_root": ROOT, "packages": [APP, IO]})


def record(root: str, path: str, line: int, decisions: int) -> str:
    return json.dumps({
        "root": f"{ROOT}\\{root}",
        "path": f"{ROOT}\\{path}",
        "function": f"f{line}",
        "line": line,
        "decisions": decisions,
    })


def shell(path: str, line: int, decisions: int) -> str:
    return record("src/main.rs", path, line, decisions)


def core(path: str, line: int, decisions: int) -> str:
    return record("src/lib.rs", path, line, decisions)


def outcome(
    *lines: str, exceptions: str | None = None
) -> tuple[FrozenList[str], int, FrozenList[str]]:
    measured = measured_of(METADATA, "\n".join(lines))
    result = run(measured, load(exceptions), "files.json")
    if not any(line.startswith("exceptions.toml (") for line in result.lines):
        assert_findings_name_the_fix(result)
    return (
        result.lines,
        result.status,
        FrozenList(
            decode_json(result.writes.get("files.json", "[]"), list[str])
        ),
    )


def shared(
    *lines: str, exceptions: str | None = None
) -> tuple[FrozenList[str], int]:
    measured = measured_of(METADATA, "\n".join(lines))
    result = share_run(measured, load(exceptions))
    if not any(line.startswith("exceptions.toml (") for line in result.lines):
        assert_findings_name_the_fix(result)
    return result.lines, result.status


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


CASES = (
    ((2, 0), (8,)),
    ((3, 2, 3), (9,)),
    ((2, 2, 2), (15,)),
    ((1,) * 5, (15,)),
    ((1,) * 6, (14,)),
    ((1,) * 6, (13,)),
    ((), (4,)),
)


@pytest.mark.parametrize(("shell_counts", "core_counts"), CASES)
def test_typescript_records_get_the_verdicts_of_rust_records(
    shell_counts: Sequence[int], core_counts: Sequence[int]
) -> None:
    rust_lines = (
        *(
            shell(f"src/s{line}.rs", line, n)
            for line, n in enumerate(shell_counts)
        ),
        *(core("src/lib.rs", line, n) for line, n in enumerate(core_counts)),
    )
    typescript_lines = (
        *(
            typescript(
                "ui" if line % 2 else "shell",
                f"packages/{'ui' if line % 2 else 'shell'}/src/s{line}.rs",
                line,
                n,
            )
            for line, n in enumerate(shell_counts)
        ),
        *(
            typescript("core", "packages/core/src/lib.rs", line, n)
            for line, n in enumerate(core_counts)
        ),
    )

    def renamed(found: FrozenList[str]) -> FrozenList[str]:
        return FrozenList(
            line.replace("src/s", "s").replace("Cargo.toml", "package.json")
            for line in found
        )

    def rust_shaped(found: FrozenList[str]) -> FrozenList[str]:
        return FrozenList(
            line
            .replace("packages/shell/src/s", "s")
            .replace("packages/ui/src/s", "s")
            .replace("the component", "the shell function")
            for line in found
        )

    rust_lines_found, rust_status, _ = outcome(*rust_lines)
    ts_lines_found, ts_status = typescript_outcome(*typescript_lines)
    assert rust_shaped(ts_lines_found) == renamed(rust_lines_found)
    assert ts_status == rust_status
    rust_share, rust_share_status = shared(*rust_lines)
    ts_share, ts_share_status = typescript_shared(*typescript_lines)
    assert ts_share == renamed(rust_share)
    assert ts_share_status == rust_share_status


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


def test_shell_exclusions_are_read_from_the_shell_files() -> None:
    assert exclusions(None) == FrozenList()
    assert exclusions("[]") == FrozenList()
    assert exclusions('["src/main.rs", "src/io.rs"]') == FrozenList((
        "src/main.rs",
        "src/io.rs",
    ))
    assert exclusions("{") is None
    assert exclusions('{"a": 1}') is None


def at(path: str, decisions: int, *, in_shell: bool = True) -> Function:
    return Function(path, 1, "f", decisions, in_shell, Role.SHELL_FUNCTION)


def test_a_manifest_run_names_its_findings_and_stale_file_exceptions() -> None:
    excepted = load(
        entry("src/live.rs", "shell")
        + entry("src/gone.rs", "shell")
        + entry("src/other.rs", "api")
        + entry("Cargo.toml", "shell")
    )
    items = (at("src/live.rs", 3), at("src/hot.rs", 3), at("src/gone.rs", 1))
    hot, stale = manifest_run(items, excepted, "Cargo.toml").findings
    assert hot == Reported(
        "shell",
        f"the shell function `f` makes 3 decisions (limit 2){MOVE}",
        "src/hot.rs",
        1,
    )
    assert stale == Reported(
        "stale-exception",
        "(src/gone.rs, shell) matches no finding; fix: remove the entry",
        "exceptions.toml",
    )


def test_a_manifest_share_run_reports_only_its_manifest_exception_stale() -> (
    None
):
    excepted = load(
        entry("src/gone.rs", "shell") + entry("Cargo.toml", "shell")
    )
    items = (at("src/gone.rs", 1), at("src/lib.rs", 30, in_shell=False))
    result = manifest_share_run(items, excepted, "Cargo.toml")
    assert tuple(found.message for found in result.findings) == (
        "(Cargo.toml, shell) matches no finding; fix: remove the entry",
    )
