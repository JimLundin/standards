import os
import sys
from hashlib import sha256
from pathlib import Path
from typing import TypedDict
lazy from collections.abc import Mapping

import pytest

from checks.base.decoding import decode_json
from checks.base.values import required
from checks.cli import gate, main
from checks.gates.typescript import (
    LOCK,
    LOCKED,
    MANIFEST,
    TOOLS,
    LockedPackage,
    ToolsLock,
    installed_tools,
    lock_mismatch,
    tools_folder,
    unlocked,
)
from checks.plan.declaration import Verdict
from checks.plan.units import pins_of
from checks.runtime.cache import cache_root
from tests.helpers import STANDARDS, assert_names_the_fix
from tests.test_gate import ERROR_PLAN, UNDECLARED, at_pins
from tests.test_shared import write

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
OXFMT = required(PINS, "OXFMT")
KNIP = required(PINS, "KNIP")
SOURCE = STANDARDS / TOOLS
NPM = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
while [ "$#" -gt 0 ]; do
	[ "$1" != --prefix ] || prefix=$2
	shift
done
mkdir -p "$prefix/node_modules"
[ -z "${RACED:-}" ] || mkdir -p "$RACED/node_modules"
echo "npm said ${NPM_STATUS:-0}"
exit "${NPM_STATUS:-0}"
"""


def real_lock() -> ToolsLock:
    return decode_json((SOURCE / LOCK).read_text(encoding="utf-8"), ToolsLock)


def at_versions(declared: str, resolved: str) -> ToolsLock:
    packages = real_lock().get("packages")
    dependencies = required(packages, "").get("dependencies", {})
    return ToolsLock(
        packages={
            **packages,
            "": LockedPackage(dependencies={**dependencies, "oxfmt": declared}),
            "node_modules/oxfmt": LockedPackage(version=resolved),
        }
    )


class Manifest(TypedDict):
    dependencies: Mapping[str, str]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "standards"
    for name in (MANIFEST, LOCK):
        write(
            folder / TOOLS, {name: (SOURCE / name).read_text(encoding="utf-8")}
        )
    write(
        folder,
        {"tools.env": (STANDARDS / "tools.env").read_text(encoding="utf-8")},
    )
    return folder


@pytest.fixture
def npm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_folder = tmp_path / "bin"
    write(bin_folder, {"npm": NPM})
    (bin_folder / "npm").chmod(0o755)
    calls = tmp_path / "calls"
    monkeypatch.setenv("PATH", f"{bin_folder}{os.pathsep}/usr/bin:/bin")
    monkeypatch.setenv("CALLS", str(calls))
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "cache"))
    return calls


def test_the_tools_lock_holds_every_tool_at_its_pin() -> None:
    assert lock_mismatch(real_lock(), PINS) is None


def test_the_tools_manifest_declares_exactly_the_locked_tools() -> None:
    manifest = decode_json(
        (SOURCE / MANIFEST).read_text(encoding="utf-8"), Manifest
    )
    assert manifest.get("dependencies") == {
        package: required(PINS, pin) for package, pin in LOCKED.items()
    }


@pytest.mark.parametrize(
    ("declared", "resolved", "locked"),
    [
        ("0.1.0", "0.1.0", "0.1.0"),
        ("0.1.0", OXFMT, f"0.1.0 and {OXFMT}"),
        (OXFMT, "0.2.0", f"{OXFMT} and 0.2.0"),
    ],
)
def test_a_lock_off_the_pin_names_the_package_and_both_versions(
    declared: str, resolved: str, locked: str
) -> None:
    assert lock_mismatch(at_versions(declared, resolved), PINS) == (
        f"locks oxfmt at {locked}, not OXFMT={OXFMT}"
    )


def test_a_tool_missing_from_the_lock_is_locked_at_nothing() -> None:
    packages = real_lock().get("packages")
    lock = ToolsLock(
        packages={
            name: package
            for name, package in packages.items()
            if name != "node_modules/knip"
        }
    )
    assert lock_mismatch(lock, PINS) == (
        f"locks knip at {KNIP} and nothing, not KNIP={KNIP}"
    )


def test_unlocked_names_the_lock_the_pins_and_the_fix(home: Path) -> None:
    pins = PINS | {"KNIP": "0.0.1"}
    message = unlocked(str(home), pins) or ""
    expected = (
        f"{home / TOOLS / LOCK} locks knip at {KNIP}, not KNIP=0.0.1"
        f" from {home / 'tools.env'}"
    )
    assert message.startswith(expected)
    assert_names_the_fix(message)
    assert unlocked(str(home), PINS) is None


def test_an_unreadable_lock_is_unlocked(home: Path) -> None:
    (home / TOOLS / LOCK).unlink()
    assert str(home / TOOLS / LOCK) in (unlocked(str(home), PINS) or "")
    write(home / TOOLS, {LOCK: "{}"})
    assert "packages" in (unlocked(str(home), PINS) or "")


def test_the_tools_install_once_into_the_folder_of_the_lock_hash(
    home: Path, npm: Path, tmp_path: Path
) -> None:
    digest = sha256((home / TOOLS / LOCK).read_bytes()).hexdigest()[:16]
    folder = tmp_path / "cache" / "typescript-tools" / digest
    assert tools_folder(str(home)) == folder
    log = tmp_path / "npm.log"
    assert installed_tools(str(home), str(log)) == folder
    assert installed_tools(str(home), str(log)) == folder
    (call,) = npm.read_text(encoding="utf-8").splitlines()
    _, _, prefix, *_ = call.split()
    assert call == f"ci --prefix {prefix} --no-audit --no-fund --loglevel=error"
    assert Path(prefix).parent == folder.parent
    assert sorted(path.name for path in folder.iterdir()) == [
        "node_modules",
        LOCK,
        MANIFEST,
    ]
    assert list(folder.parent.iterdir()) == [folder]
    assert log.read_text(encoding="utf-8") == "npm said 0\n"


def test_a_failed_install_leaves_no_folder_behind(
    home: Path, npm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NPM_STATUS", "3")
    log = tmp_path / "npm.log"
    assert installed_tools(str(home), str(log)) == Verdict(
        "failed", f"npm ci of {TOOLS} failed"
    )
    assert npm.is_file()
    assert log.read_text(encoding="utf-8") == "npm said 3\n"
    assert not list(tools_folder(str(home)).parent.iterdir())


def test_an_install_another_run_finished_first_is_used(
    home: Path, npm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tools_folder(str(home))
    monkeypatch.setenv("RACED", str(folder))
    assert installed_tools(str(home), str(tmp_path / "log")) == folder
    assert npm.is_file()
    assert list(folder.iterdir()) == [folder / "node_modules"]
    assert list(folder.parent.iterdir()) == [folder]


def test_without_npm_the_install_is_skipped_with_a_fix(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "cache"))
    found = installed_tools(str(home), str(tmp_path / "log"))
    assert isinstance(found, Verdict)
    assert (found.status, found.reason) == ("skipped", "npm not installed")
    assert found.fix
    assert not (tmp_path / "cache").exists()


def command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    home: Path,
    *flags: str,
) -> tuple[int, str, str]:
    monkeypatch.setattr("checks.cli.standards", lambda: home)
    monkeypatch.setattr(sys, "argv", ["checks", "typescript-tools", *flags])
    status = main()
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def test_the_command_prints_the_folder_and_installs_on_request(
    home: Path,
    npm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = tools_folder(str(home))
    assert command(monkeypatch, capsys, home) == (0, f"{folder}\n", "")
    assert not npm.exists()
    assert command(monkeypatch, capsys, home, "--install") == (
        0,
        f"{folder}\n",
        "",
    )
    assert (folder / "node_modules").is_dir()


def test_the_command_fails_a_lock_off_its_pins_before_installing(
    home: Path,
    npm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pins = (home / "tools.env").read_text(encoding="utf-8")
    write(home, {"tools.env": pins.replace("\nOXFMT=", "\nOXFMT=0.0.1\n#")})
    status, out, err = command(monkeypatch, capsys, home, "--install")
    assert (status, out) == (2, "")
    assert err.startswith("checks typescript-tools: ")
    assert "not OXFMT=0.0.1" in err
    assert not npm.exists()
    write(home, {"tools.env": f"PYTHON={required(PINS, 'PYTHON')}\n"})
    status, out, err = command(monkeypatch, capsys, home)
    assert (status, out) == (2, "")
    assert err == (
        f"checks typescript-tools: {home / 'tools.env'} pins no"
        " CLOUDFLARE_OXLINT_CONFIG; fix: add a CLOUDFLARE_OXLINT_CONFIG=version"
        " line\n"
    )
    write(home, {"tools.env": "OXFMT=0.0.1\n"})
    status, out, err = command(monkeypatch, capsys, home)
    assert (status, out) == (2, "")
    assert "PYTHON" in err


def test_the_command_reports_a_failed_install_with_npm_output(
    home: Path,
    npm: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("NPM_STATUS", "1")
    assert command(monkeypatch, capsys, home, "--install") == (
        1,
        "",
        f"npm said 1\nnpm ci of {TOOLS} failed\n",
    )
    assert npm.is_file()
    monkeypatch.setenv("PATH", str(home / "nothing"))
    status, out, err = command(monkeypatch, capsys, home, "--install")
    assert (status, out) == (1, "")
    assert err.startswith("npm not installed; fix: ")


def test_the_command_reports_a_cache_it_cannot_write(
    home: Path,
    npm: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write(tmp_path, {"blocked": ""})
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "blocked"))
    status, out, err = command(monkeypatch, capsys, home, "--install")
    assert (status, out) == (1, "")
    assert str(tmp_path / "blocked") in err
    assert not npm.exists()


def test_the_typescript_gate_fails_a_lock_off_its_pins_before_any_unit(
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "project").mkdir()
    monkeypatch.chdir(tmp_path / "project")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("UV_PYTHON", "unset")
    at_pins(monkeypatch)
    monkeypatch.setattr("checks.cli.standards", lambda: home)
    pins = (home / "tools.env").read_text(encoding="utf-8")
    write(home, {"tools.env": pins.replace("\nKNIP=", "\nKNIP=0.0.1\n#")})
    assert gate(("typescript", "--verify")) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert f"not KNIP=0.0.1 from {home / 'tools.env'}" in captured.err
    assert UNDECLARED not in captured.err
    assert gate(("python", "--verify")) == 1
    assert "KNIP" not in capsys.readouterr().err


def test_a_lock_off_its_pins_answers_the_verification_plan_with_an_error(
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "project").mkdir()
    monkeypatch.chdir(tmp_path / "project")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("UV_PYTHON", "unset")
    at_pins(monkeypatch)
    monkeypatch.setattr("checks.cli.standards", lambda: home)
    pins = (home / "tools.env").read_text(encoding="utf-8")
    write(home, {"tools.env": pins.replace("\nKNIP=", "\nKNIP=0.0.1\n#")})
    assert gate(("typescript", "--verify-plan")) == 2
    captured = capsys.readouterr()
    assert captured.out == ERROR_PLAN
    assert f"not KNIP=0.0.1 from {home / 'tools.env'}" in captured.err


def test_the_cache_root_follows_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "set"))
    assert cache_root() == tmp_path / "set"
    monkeypatch.delenv("STANDARDS_CACHE")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert cache_root() == tmp_path / "xdg" / "standards"
    monkeypatch.setattr("sys.platform", "win32")
    assert cache_root() == tmp_path / "local" / "standards"
    monkeypatch.delenv("LOCALAPPDATA")
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert cache_root() == tmp_path / "home" / ".cache" / "standards"
