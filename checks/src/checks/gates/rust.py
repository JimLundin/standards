from ordered import FrozenList

from checks.gates.shared import SCC
from checks.plan.tools import Tool
lazy from checks.plan.arguments import Tier


def cargo(pin: str, command: str, tier: Tier = "commit") -> Tool:
    return Tool(
        pin,
        FrozenList(("cargo", command, "--version")),
        f"cargo install --locked cargo-{command}@{{}}",
        tier,
    )


def tools(standards: str) -> FrozenList[Tool]:
    return FrozenList((
        cargo("NEXTEST", "nextest"),
        Tool(
            "SCCACHE",
            FrozenList(("sccache", "--version")),
            "cargo install --locked sccache@{}",
        ),
        Tool(
            "RUST_DECISIONS",
            FrozenList(("rust-decisions", "--version")),
            f"cargo install --locked --path {standards}/rust/measure",
        ),
        cargo("CARGO_MUTANTS", "mutants", "release"),
        cargo("CARGO_MACHETE", "machete", "release"),
        SCC,
    ))
