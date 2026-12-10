from typing import Final
lazy from pathlib import Path

from checks.cli import package_of
from checks.plan.tools import Tool
from checks.runtime.pins import RUNTIME, Pins, read_pins
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import STANDARDS, present
from standards_testkit.worktrees import write
lazy from checks.base.sides import Language

from standards_rust.gates import rust
from standards_rust.rules.cargo_commands import install_fix, program_of

PINS: Final = Pins(
    python="3.15.2",
    versions=FrozenOrderedDict({"PYTHON": "3.15.2", "NODE": "26.13.1"}),
)
NODE: Final = Tool(
    pin="NODE",
    version=FrozenList(("node", "--version")),
    install="nvm install {}, or another way to put Node {} on PATH",
)


def test_a_cargo_subcommand_is_the_program_cargo_runs() -> None:
    nextest = Tool(
        pin="NEXTEST",
        version=FrozenList(("cargo", "nextest", "--version")),
        install="",
    )
    assert program_of(nextest) == "cargo-nextest"
    assert (
        program_of(
            Tool(pin="CARGO", version=FrozenList(("cargo",)), install="")
        )
        == "cargo"
    )
    assert program_of(NODE) == "node"


def test_a_missing_tool_s_fix_runs_its_pinned_install() -> None:
    nextest = Tool(
        pin="NEXTEST",
        version=FrozenList(("cargo", "nextest", "--version")),
        install="cargo install --locked cargo-nextest@{}",
    )
    pins = FrozenOrderedDict({"NEXTEST": "0.9.152", **PINS.versions})
    tools = FrozenList((NODE, nextest))
    assert install_fix("cargo-nextest", tools=tools, pins=pins) == (
        "run cargo install --locked cargo-nextest@0.9.152"
    )
    assert install_fix("node", tools=tools, pins=pins) == (
        "run nvm install 26.13.1, or another way to put Node 26.13.1 on PATH"
    )


def test_a_tool_without_a_pin_or_a_declaration_is_installed_by_name() -> None:
    assert install_fix(
        "cargo", tools=FrozenList((NODE,)), pins=PINS.versions
    ) == ("install cargo")
    assert install_fix(
        "node", tools=FrozenList((NODE,)), pins=FrozenOrderedDict()
    ) == ("install node")


PROJECT: Final = STANDARDS.as_posix()


def pins_checked(language: Language, project: str = PROJECT) -> FrozenList[str]:
    declared = present(package_of(language)).tools(
        STANDARDS.as_posix(), project=project
    )
    return FrozenList(tool.pin for tool in (*RUNTIME, *declared))


def test_every_declared_tool_names_a_pin_of_tools_env() -> None:
    versions = present(read_pins(STANDARDS)).versions
    declared = rust.tools("home", project="home")
    assert all(tool.pin in versions for tool in declared)
    assert all(tool.version and tool.install for tool in declared)


def test_the_run_checks_the_pins_of_every_tool() -> None:
    assert pins_checked("rust") == (
        "UV",
        "PYTHON",
        "RUST",
        "NEXTEST",
        "SCCACHE",
        "CARGO_MUTANTS",
        "CARGO_MACHETE",
        "SCC",
    )


def test_a_project_with_its_own_toolchain_needs_no_rust_pin(
    tmp_path: Path,
) -> None:
    write(tmp_path, files=FrozenOrderedDict({"rust-toolchain.toml": ""}))
    assert "RUST" not in pins_checked("rust", tmp_path.as_posix())


RUSTUP: Final = (
    f"rustup toolchain install {{}} --component {rust.COMPONENTS}"
    f" --target {rust.CORE_TARGET}"
)


def test_the_gate_names_the_command_that_installs_each_tool() -> None:
    assert FrozenList(
        tool.install for tool in rust.tools("/s", project="/p")
    ) == (
        RUSTUP,
        "cargo install --locked cargo-nextest@{}",
        "cargo install --locked sccache@{}",
        "cargo install --locked cargo-mutants@{}",
        "cargo install --locked cargo-machete@{}",
        "go install github.com/boyter/scc/v4@v{}",
    )


def test_the_gate_probes_each_tool_for_its_version() -> None:
    assert FrozenList(
        tool.version for tool in rust.tools("/s", project="/p")
    ) == (
        ("rustup", "which", "--toolchain", "{}", "rust-analyzer"),
        ("cargo", "nextest", "--version"),
        ("sccache", "--version"),
        ("cargo", "mutants", "--version"),
        ("cargo", "machete", "--version"),
        ("scc", "--version"),
    )
