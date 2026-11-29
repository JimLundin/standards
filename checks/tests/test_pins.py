import tomllib
from importlib.metadata import version

from checks.core.units import pins_of
from tests.helpers import STANDARDS


def test_rust_decisions_is_pinned_at_the_version_of_rust_measure() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    manifest = tomllib.loads(
        (STANDARDS / "rust/measure/Cargo.toml").read_text(encoding="utf-8")
    )
    assert pins["RUST_DECISIONS"] == manifest["package"]["version"]


def test_pins_are_the_name_and_version_lines() -> None:
    text = "# NODE=1\nNODE=26.13.1\nlower=1\nUV=0.13.8\n"
    assert dict(pins_of(text)) == {"NODE": "26.13.1", "UV": "0.13.8"}


def test_the_checks_run_vulture_at_its_pin() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    assert version("vulture") == pins["VULTURE"]


def test_the_shellcheck_checksums_are_of_its_pin() -> None:
    pins = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
    sums = (STANDARDS / "shellcheck.sha256").read_text(encoding="utf-8")
    archives = [line.split("  ")[1] for line in sums.splitlines()]
    assert archives
    assert all(
        archive.startswith(f"shellcheck-v{pins['SHELLCHECK']}.")
        for archive in archives
    )
