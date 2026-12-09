import json
from dataclasses import replace
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import InvalidInputError
from checks.rules.repository.shell import (
    Failure,
    Function,
    Role,
    manifest_run,
    manifest_share_run,
)
from ordered.types import FrozenList
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import decode_json, entry, load

from standards_rust.rules.cargo import IncompleteMetadataError
from standards_rust.rules.shell import (
    CARGO,
    RUST_MEASURE,
    MissingMeasurementsError,
    measures_of,
    run,
    share_run,
    targets,
    wanted,
)
from tests.texts import measured_of, read_metadata
from tests.texts import shell_measured as measured
from tests.texts import shell_records as records

MOVE: Final = (
    "; fix: move the decisions into pure functions of the core and call them"
    " from the shell, or, if it can't apply, a `shell` exception with its"
    " reason"
)


ROOT: Final = "C:\\work"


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


APP: Final = package(
    "app",
    target("src/main.rs", "bin"),
    target("src/lib.rs", "lib"),
    target("tests/it.rs", "test"),
    target("build.rs", "custom-build"),
)


IO: Final = package("io", target("io/src/lib.rs", "rlib"), layer="shell")


METADATA: Final = json.dumps({"workspace_root": ROOT, "packages": [APP, IO]})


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


def failure(path: str, error: str) -> str:
    return json.dumps({
        "root": f"{ROOT}\\src\\main.rs",
        "path": path,
        "error": error,
    })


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


def test_binaries_libraries_and_shell_packages_are_measured() -> None:
    assert targets(read_metadata(METADATA)) == {
        f"{ROOT}\\src/main.rs": True,
        f"{ROOT}\\src/lib.rs": False,
        f"{ROOT}\\io/src/lib.rs": True,
    }


def test_a_measured_target_without_a_source_names_its_package() -> None:
    sourceless = package("app", {"kind": ["bin"]})
    text = json.dumps({"workspace_root": ROOT, "packages": [sourceless]})
    with pytest.raises(IncompleteMetadataError, match="for app needs"):
        _ = targets(read_metadata(text))


def test_a_record_without_an_error_or_measurements_names_its_path() -> None:
    bare = json.dumps({"root": f"{ROOT}\\src\\main.rs", "path": "src/a.rs"})
    with pytest.raises(MissingMeasurementsError, match=r"for src/a\.rs lacks"):
        _ = measured(bare, {}, ROOT)


def test_missing_measures_want_no_records() -> None:
    assert wanted(None) == FrozenList()


def test_measures_are_read_relative_to_the_workspace() -> None:
    roots_of = {f"{ROOT}\\src/main.rs": True}
    assert measured(shell("src/a.rs", 3, 2), roots_of, ROOT) == Function(
        "src/a.rs", 3, "f3", 2, in_shell=True, role=Role.SHELL_FUNCTION
    )
    assert measured(core("src/a.rs", 3, 2), roots_of, ROOT) == Function(
        "src/a.rs", 3, "f3", 2, in_shell=False, role=Role.SHELL_FUNCTION
    )
    assert measured(
        failure("C:/work/src/../x.rs", "line 1: expected `)`"), roots_of, ROOT
    ) == Failure("x.rs", "line 1: expected `)`", RUST_MEASURE)
    assert measured(failure("/elsewhere/x.rs", "gone"), roots_of, ROOT) == (
        Failure("/elsewhere/x.rs", "gone", RUST_MEASURE)
    )


def test_records_skip_other_lines_and_duplicates() -> None:
    lines = (
        "warning: something",
        shell("src/main.rs", 1, 1),
        shell("src/main.rs", 1, 1),
        core("src/lib.rs", 1, 2),
    )
    assert records(lines, read_metadata(METADATA)) == (
        Function(
            "src/main.rs", 1, "f1", 1, in_shell=True, role=Role.SHELL_FUNCTION
        ),
        Function(
            "src/lib.rs", 1, "f1", 2, in_shell=False, role=Role.SHELL_FUNCTION
        ),
    )


def test_a_thin_shell_passes() -> None:
    lines, status, files = outcome(
        shell("src/main.rs", 1, 2),
        shell("src/io.rs", 1, 0),
        core("src/lib.rs", 1, 8),
        core("src/shared.rs", 1, 0),
        shell("src/shared.rs", 5, 0),
    )
    assert lines == ("shell makes 2 of 10 decisions",)
    assert status == 0
    assert files == ("src/main.rs", "src/io.rs")


def test_shell_files_include_shell_libraries() -> None:
    lines, status, files = outcome(
        record("io/src/lib.rs", "io/src/lib.rs", 1, 1),
        record("io/src/lib.rs", "src/shared.rs", 1, 0),
        core("src/shared.rs", 1, 0),
        core("src/lib.rs", 1, 9),
    )
    assert lines == ("shell makes 1 of 10 decisions",)
    assert status == 0
    assert files == ("io/src/lib.rs",)


def test_no_shell() -> None:
    assert outcome(core("src/lib.rs", 1, 2)) == (("no shell",), 0, ())
    assert outcome() == (("no shell",), 0, ())


def test_complex_shell_functions_fail() -> None:
    lines, status, _ = outcome(
        shell("src/main.rs", 7, 3),
        shell("src/main.rs", 9, 2),
        record("io/src/lib.rs", "io/src/lib.rs", 4, 3),
        core("src/lib.rs", 4, 9),
    )
    assert lines == (
        f"src/main.rs:7: the shell function `f7` makes 3 decisions (limit 2){MOVE}",
        f"io/src/lib.rs:4: the shell function `f4` makes 3 decisions (limit 2){MOVE}",
        "Found 2 issues",
    )
    assert status == 1


def test_a_shell_exception_lifts_the_function_limit_for_its_file_only() -> None:
    lines, status, _ = outcome(
        shell("src/main.rs", 7, 3),
        shell("src/cli.rs", 9, 3),
        exceptions=entry("src/main.rs", "shell"),
    )
    assert lines == (
        f"src/cli.rs:9: the shell function `f9` makes 3 decisions (limit 2){MOVE}",
        "Found 1 issues",
    )
    assert status == 1


@pytest.mark.parametrize(
    "exceptions",
    [entry("src/*.rs", "api"), entry("Cargo.toml", "shell"), "", None],
)
def test_other_exceptions_leave_the_function_limit(
    exceptions: str | None,
) -> None:
    lines, status, _ = outcome(
        shell("src/main.rs", 7, 3), exceptions=exceptions
    )
    assert next(reversed(lines)) == "Found 1 issues"
    assert status == 1


def test_unmeasured_files_fail_unless_excepted() -> None:
    broken = failure(f"{ROOT}\\src\\gen.rs", "No such file")
    lines, status, _ = outcome(broken, shell("src/main.rs", 1, 1))
    assert lines == (
        (
            "src/gen.rs: cannot be measured: No such file; fix: make the file"
            " parse as Rust so rust-decisions measures it, or, if it can't"
            " apply, a `shell` exception with its reason"
        ),
        "Found 1 issues",
    )
    assert status == 1
    assert outcome(broken, exceptions=entry("src/gen.rs", "shell"))[:2] == (
        ("no shell",),
        0,
    )


def test_the_shell_share_applies_from_twenty_decisions() -> None:
    shell_lines = (shell("src/main.rs", line, 2) for line in range(3))
    lines, status = shared(*shell_lines, core("src/lib.rs", 1, 15))
    assert lines == (
        f"Cargo.toml: the shell makes 6 of 21 decisions (limit 25%){MOVE}",
        "Found 1 issues",
    )
    assert status == 1


def test_the_shell_share_boundaries() -> None:
    def share(functions: int, core_decisions: int) -> FrozenList[str]:
        shell_lines = tuple(
            shell("src/main.rs", line, 1) for line in range(functions)
        )
        lines, _ = shared(*shell_lines, core("src/lib.rs", 1, core_decisions))
        return lines

    assert share(5, 15) == ("shell makes 5 of 20 decisions",)
    assert share(6, 14) == (
        f"Cargo.toml: the shell makes 6 of 20 decisions (limit 25%){MOVE}",
        "Found 1 issues",
    )
    assert share(6, 13) == ("shell makes 6 of 19 decisions",)


def test_a_shell_exception_on_cargo_toml_lifts_the_share_limit() -> None:
    shell_lines = (shell("src/main.rs", line, 2) for line in range(10))
    lines, status = shared(
        *shell_lines, exceptions=entry("Cargo.toml", "shell")
    )
    assert lines == ("shell makes 20 of 20 decisions",)
    assert status == 0


def test_an_api_exception_on_cargo_toml_leaves_the_share_limit() -> None:
    shell_lines = (shell("src/main.rs", line, 2) for line in range(10))
    lines, status = shared(*shell_lines, exceptions=entry("Cargo.toml", "api"))
    assert next(iter(lines)).startswith("Cargo.toml: the shell makes 20 of 20")
    assert status == 1


def test_the_package_check_leaves_the_share_to_the_project_s_unit() -> None:
    shell_lines = (shell("src/main.rs", line, 2) for line in range(10))
    lines, status, _ = outcome(*shell_lines)
    assert lines == ("shell makes 20 of 20 decisions",)
    assert status == 0


def test_malformed_measurement_fails_the_shell_check() -> None:
    with pytest.raises(InvalidInputError, match="DecisionRecord"):
        _ = records(("src/main.rs|f1|2",), read_metadata(METADATA))


def test_shell_finding_removal_makes_the_exception_stale() -> None:
    entries = entry("src/*.rs", "shell")
    _, live, _ = outcome(shell("src/main.rs", 1, 3), exceptions=entries)
    assert live == 0
    lines, status, _ = outcome(shell("src/main.rs", 1, 2), exceptions=entries)
    assert status == 1
    first, *_ = lines
    assert "exceptions.toml (src/*.rs, shell)" in first
    _, clean, _ = outcome(shell("src/main.rs", 1, 2))
    assert clean == 0


def test_shell_share_removal_makes_the_manifest_exception_stale() -> None:
    entries = entry("Cargo.toml", "shell")
    lines, status = shared(shell("src/main.rs", 1, 1), exceptions=entries)
    assert status == 1
    first, *_ = lines
    assert "exceptions.toml (Cargo.toml, shell)" in first


def test_unread_measures_cannot_make_a_shell_exception_stale() -> None:
    unread = replace(measured_of(METADATA, ""), measures=None)
    result = run(unread, load(entry("src/*.rs", "shell")), "files.json")
    assert result.status == 0


def test_incomplete_measurement_cannot_make_a_shell_exception_stale() -> None:
    broken = failure(f"{ROOT}\\src\\missing.rs", "No such file")
    entries = entry("src/missing.rs", "shell") + entry("src/other.rs", "shell")
    _, local, _ = outcome(broken, exceptions=entries)
    _, project = shared(broken, exceptions=entry("Cargo.toml", "shell"))
    assert local == project == 0


def test_shell_findings_name_their_rule() -> None:
    broken = failure(f"{ROOT}\\src\\gen.rs", "No such file")
    measured = measured_of(METADATA, broken)
    found = run(measured, load(None), "files.json").findings
    assert tuple(finding.rule for finding in found) == ("shell",)
    over = "\n".join((
        *(shell("src/main.rs", line, 2) for line in range(3)),
        core("src/lib.rs", 1, 15),
    ))
    shared_found = share_run(measured_of(METADATA, over), load(None)).findings
    assert tuple(finding.rule for finding in shared_found) == ("shell-share",)


def test_an_excessive_share_keeps_function_exceptions_live() -> None:
    thick = tuple(shell("src/main.rs", line, 3) for line in range(7))
    _, status, _ = outcome(*thick, exceptions=entry("src/*.rs", "shell"))
    assert status == 0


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
def test_rust_records_get_the_verdicts_of_the_core_shell_rule(
    shell_counts: Sequence[int], core_counts: Sequence[int]
) -> None:
    rust_lines = (
        *(
            shell(f"src/s{line}.rs", line, n)
            for line, n in enumerate(shell_counts)
        ),
        *(core("src/lib.rs", line, n) for line, n in enumerate(core_counts)),
    )
    items = measures_of(measured_of(METADATA, "\n".join(rust_lines)))
    found, status, _ = outcome(*rust_lines)
    expected = manifest_run(items, load(None), CARGO)
    assert (found, status) == (expected.lines, expected.status)
    share, share_status = shared(*rust_lines)
    expected_share = manifest_share_run(items, load(None), CARGO)
    assert (share, share_status) == (
        expected_share.lines,
        expected_share.status,
    )
