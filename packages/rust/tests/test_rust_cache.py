import sys
lazy from pathlib import Path

import pytest
from checks.base.values import Outcome
from checks.cli import commanded_by
from checks.runtime.git import git as run_git
from ordered.types import FrozenList

from standards_rust.gates import rust_cache as mtimes
from standards_rust.rules import target_cache

RUSTC = f"""\
#!{sys.executable}
import os
import sys

print("rustc 1.99.0-nightly")
print("no toolchain", file=sys.stderr)
sys.exit(int(os.environ.get("RUSTC_STATUS", "0")))
"""
SOURCES = ("Cargo.toml", "Cargo.lock", "core/src/lib.rs", "shell/src/main.rs")


def git(directory: Path, *arguments: str) -> str:
    result = run_git(str(directory), *arguments)
    result.check_returncode()
    return result.stdout


def write(project: Path, path: str, text: str) -> None:
    located = project / path
    located.parent.mkdir(parents=True, exist_ok=True)
    _ = located.write_text(text)


def commit(project: Path, message: str) -> str:
    _ = git(project, "add", "-A")
    _ = git(project, "commit", "-q", "-m", message)
    return git(project, "rev-parse", "HEAD").strip()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "gitconfig"
    _ = empty.write_text("[user]\nname = t\nemail = t@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    directory = tmp_path / "project"
    _ = git(tmp_path, "init", "-q", "project")
    for path in SOURCES:
        write(directory, path, f"{path}\n")
    write(directory, ".gitignore", "/target/\n")
    _ = commit(directory, "first")
    return directory


def built(project: Path, commit: str) -> None:
    write(project, f"target/{target_cache.BUILT_FROM}", f"{commit}\n")


def mtime(project: Path, path: str) -> int:
    return int((project / path).stat().st_mtime)


def head(project: Path) -> str:
    return git(project, "rev-parse", "HEAD").strip()


def restored(project: Path) -> Outcome:
    return mtimes.restore(str(project), "target")


def test_only_the_files_changed_since_the_build_are_newer(
    project: Path,
) -> None:
    built(project, head(project))
    write(project, "core/src/lib.rs", "changed\n")
    _ = commit(project, "second")
    outcome = restored(project)
    assert outcome.status == 0
    assert outcome.lines[1:] == ("core/src/lib.rs",)
    assert mtime(project, "shell/src/main.rs") == target_cache.SETTLED
    assert mtime(project, "Cargo.toml") == target_cache.SETTLED
    assert mtime(project, "core/src/lib.rs") > target_cache.SETTLED


def test_an_uncommitted_edit_counts_as_changed(project: Path) -> None:
    built(project, head(project))
    write(project, "shell/src/main.rs", "edited\n")
    assert restored(project).lines[1:] == ("shell/src/main.rs",)
    assert mtime(project, "shell/src/main.rs") > target_cache.SETTLED


def test_a_deleted_source_is_listed_and_skipped(project: Path) -> None:
    built(project, head(project))
    _ = git(project, "rm", "-q", "shell/src/main.rs")
    _ = commit(project, "second")
    outcome = restored(project)
    assert outcome.lines[1:] == ("shell/src/main.rs",)
    assert mtime(project, "core/src/lib.rs") == target_cache.SETTLED


def test_the_command_restores_the_default_target(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    built(project, head(project))
    monkeypatch.chdir(project)
    assert commanded_by(("mtimes", "restore")) == 0
    assert capsys.readouterr().out == (
        f"mtimes: reusing target built from {head(project)}, 0 files changed\n"
    )


@pytest.mark.parametrize(
    "path",
    [
        "Cargo.lock",
        "core/Cargo.toml",
        "core/build.rs",
        "rust-toolchain.toml",
        "clippy.toml",
        ".cargo/config.toml",
    ],
)
def test_a_changed_build_config_falls_back_to_a_full_build(
    project: Path, path: str
) -> None:
    first = head(project)
    built(project, first)
    write(project, path, "changed\n")
    _ = commit(project, "second")
    outcome = restored(project)
    assert outcome == Outcome(
        FrozenList((f"mtimes: full build: {path} changed since {first}",))
    )
    assert mtime(project, "core/src/lib.rs") > target_cache.SETTLED


def test_a_missing_target_or_stamp_falls_back_to_a_full_build(
    project: Path,
) -> None:
    assert restored(project).lines == (
        "mtimes: full build: no restored target",
    )
    (project / "target").mkdir()
    assert restored(project).lines == (
        "mtimes: full build: target/.built-from holds no commit",
    )
    assert mtime(project, "core/src/lib.rs") > target_cache.SETTLED


def test_an_unknown_commit_falls_back_to_a_full_build(project: Path) -> None:
    unknown = "f" * 40
    built(project, unknown)
    absent = (
        f"mtimes: full build: target/.built-from names {unknown},"
        " absent from the checkout"
    )
    assert restored(project).lines == (absent,)


def test_a_shallow_checkout_fetches_the_built_commit(
    project: Path, tmp_path: Path
) -> None:
    first = head(project)
    write(project, "core/src/lib.rs", "changed\n")
    _ = commit(project, "second")
    shallow = tmp_path / "shallow"
    _ = git(tmp_path, "clone", "-q", "--depth=1", project.as_uri(), "shallow")
    _ = git(project, "config", "uploadpack.allowAnySHA1InWant", "true")
    built(shallow, first)
    outcome = mtimes.restore(str(shallow), "target")
    assert outcome.lines[1:] == ("core/src/lib.rs",)


def test_record_writes_the_head_commit(project: Path) -> None:
    (project / "target").mkdir()
    outcome = mtimes.record(str(project), "target")
    stamp = project / "target" / target_cache.BUILT_FROM
    assert outcome == Outcome(
        FrozenList((f"mtimes: target built from {head(project)}",))
    )
    assert stamp.read_text(encoding="utf-8") == f"{head(project)}\n"


def test_record_without_a_target_fails(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(project)
    assert commanded_by(("mtimes", "record")) == 1
    assert capsys.readouterr().out == (
        "mtimes: no target or no commit to record\n"
    )


@pytest.mark.usefixtures("project")
def test_an_unknown_command_is_refused() -> None:
    with pytest.raises(SystemExit) as refused:
        _ = commanded_by(("mtimes", "save"))
    assert refused.value.code == 2


def test_a_workspace_below_the_repository_root_dates_its_changes(
    project: Path,
) -> None:
    write(project, "rust/.gitignore", "/target/\n")
    write(project, "rust/src/lib.rs", "first\n")
    first = commit(project, "workspace")
    write(project, "rust/target/.built-from", f"{first}\n")
    write(project, "rust/src/lib.rs", "changed\n")
    _ = commit(project, "second")
    outcome = mtimes.restore(str(project / "rust"), "target")
    assert outcome.lines[1:] == ("rust/src/lib.rs",)
    assert mtime(project, "rust/src/lib.rs") > target_cache.SETTLED
    assert mtime(project, "core/src/lib.rs") == target_cache.SETTLED


def test_a_config_change_above_the_workspace_falls_back_to_a_full_build(
    project: Path,
) -> None:
    write(project, "rust/.gitignore", "/target/\n")
    first = commit(project, "workspace")
    write(project, "rust/target/.built-from", f"{first}\n")
    write(project, ".cargo/config.toml", "changed\n")
    _ = commit(project, "second")
    outcome = mtimes.restore(str(project / "rust"), "target")
    assert outcome.lines == (
        f"mtimes: full build: .cargo/config.toml changed since {first}",
    )


def test_a_symlink_is_dated_without_following_it(project: Path) -> None:
    (project / "link").symlink_to("missing")
    first = commit(project, "link")
    built(project, first)
    assert restored(project).status == 0
    assert int((project / "link").lstat().st_mtime) == target_cache.SETTLED


@pytest.fixture
def crate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    stub = tmp_path / "bin/rustc"
    write(tmp_path, "bin/rustc", RUSTC)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(stub.parent))
    directory = tmp_path / "crate"
    directory.mkdir()
    monkeypatch.chdir(directory)
    return directory


def test_the_key_hashes_the_compiler_and_an_absent_lock(
    crate: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert commanded_by(("target-key", "p-Linux")) == 0
    assert capsys.readouterr().out == (
        "family=p-Linux-6819a79c6bf6fbdd-\n"
        "key=p-Linux-6819a79c6bf6fbdd-e3b0c44298fc1c14\n"
    )
    assert not list(crate.iterdir())


def test_the_key_hashes_the_toolchain_files_and_the_lock(crate: Path) -> None:
    write(crate, "rust-toolchain.toml", "[toolchain]\n")
    write(crate, "rust-toolchain", "nightly\n")
    write(crate, "Cargo.lock", "lock\n")
    assert mtimes.keyed(str(crate), "p-Linux") == Outcome(
        FrozenList((
            "family=p-Linux-8722c08bb3ba0dde-",
            "key=p-Linux-8722c08bb3ba0dde-d8c9f2728aa278eb",
        ))
    )


@pytest.mark.usefixtures("crate")
def test_a_failing_compiler_stops_the_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RUSTC_STATUS", "1")
    assert commanded_by(("target-key", "p-Linux")) == 1
    told = capsys.readouterr()
    assert not told.out
    assert told.err == "target-key: rustc -V failed: no toolchain\n"


@pytest.mark.usefixtures("crate")
def test_a_missing_compiler_stops_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "bin/rustc").unlink()
    assert commanded_by(("target-key", "p-Linux")) == 1
    told = capsys.readouterr()
    assert not told.out
    assert told.err.startswith("target-key: rustc -V failed: ")
    assert "rustc" in told.err.removeprefix("target-key: rustc -V failed: ")
