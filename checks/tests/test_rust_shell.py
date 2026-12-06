import json
lazy from collections.abc import Mapping, Sequence

import pytest
from ordered.types import FrozenList
from standards_rust.rules.shell import run, share_run
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import decode_json, entry, load

from checks.base.values import Finding as Reported
from checks.rules.repository.rust_shell import (
    Function,
    Role,
    manifest_run,
    manifest_share_run,
)
from tests.texts import (
    exclusions,
    measured_of,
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
