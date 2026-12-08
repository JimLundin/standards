from checks.cli import gate_tools, package_of
from checks.runtime.pins import read_pins
from ordered.types import FrozenList
from standards_testkit.helpers import STANDARDS
lazy from checks.base.sides import Language
lazy from checks.plan.results import Tier

from standards_typescript.gates import typescript


def pins_checked(language: Language, tier: Tier) -> FrozenList[str]:
    return FrozenList(
        tool.pin for tool in gate_tools(package_of(language), tier, STANDARDS)
    )


def test_every_declared_tool_names_a_pin_of_tools_env() -> None:
    versions = read_pins(STANDARDS).versions
    declared = typescript.tools("home")
    assert all(tool.pin in versions for tool in declared)
    assert all(tool.version and tool.install for tool in declared)


MEASURE = (
    "npm ci --prefix /s/packages/typescript/config/measure"
    " && npm install -g /s/packages/typescript/config/measure"
)
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)


def test_the_gate_checks_the_pins_its_tier_runs() -> None:
    step_typescript = (
        "UV",
        "PYTHON",
        "NODE",
        "TS_MEASURE",
        "VITEST",
        "EFFECT",
        "EFFECT",
    )
    assert pins_checked("typescript", "commit") == step_typescript[:4]
    assert pins_checked("typescript", "step") == step_typescript
    assert pins_checked("typescript", "release") == (
        *step_typescript,
        "STRYKER",
        "SCC",
    )


def test_the_gate_names_the_command_that_installs_each_tool() -> None:
    assert FrozenList(tool.install for tool in typescript.tools("/s")) == (
        "nvm install {}, or another way to put Node {} on PATH",
        MEASURE,
        "npm install -D vitest@{} @vitest/coverage-v8@{}",
        "npm install effect@{} && npm install -D @effect/vitest@{}",
        "npm install effect@{} && npm install -D @effect/vitest@{}",
        STRYKER,
        "go install github.com/boyter/scc/v4@v{}",
    )


def test_the_gate_probes_each_tool_for_its_version() -> None:
    vitest = "require('./node_modules/vitest/package.json')"
    effect = "require('./node_modules/effect/package.json')"
    bridge = "require('./node_modules/@effect/vitest/package.json')"
    stryker = "require('./node_modules/@stryker-mutator/core/package.json')"
    assert FrozenList(tool.version for tool in typescript.tools("/s")) == (
        ("node", "--version"),
        ("typescript-measure", "--version"),
        ("node", "-p", f"{vitest}.version"),
        ("node", "-p", f"{bridge} && {effect}.version"),
        ("node", "-p", f"{bridge}.version"),
        ("node", "-p", f"{stryker}.version"),
        ("scc", "--version"),
    )
