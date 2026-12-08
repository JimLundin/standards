lazy from pathlib import Path

import pytest
from checks.base.values import required
from checks.cli import gate_tools, package_of
from checks.runtime.pins import read_pins, unpinned
from ordered.types import FrozenList
from standards_testkit.helpers import STANDARDS
from standards_testkit.worktrees import write
lazy from checks.base.sides import Language
lazy from checks.plan.results import Tier

from standards_typescript.gates import typescript

MEASURED = (STANDARDS / "packages/typescript/config/measure").as_posix()


def pins_checked(language: Language, tier: Tier) -> FrozenList[str]:
    return FrozenList(
        tool.pin
        for tool in gate_tools(package_of(language), tier, STANDARDS, MEASURED)
    )


def test_every_declared_tool_names_a_pin_of_tools_env() -> None:
    versions = read_pins(STANDARDS).versions
    declared = typescript.tools("home", MEASURED)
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
    assert FrozenList(
        tool.install for tool in typescript.tools("/s", MEASURED)
    ) == (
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
    assert FrozenList(
        tool.version for tool in typescript.tools("/s", MEASURED)
    ) == (
        ("node", "--version"),
        ("typescript-measure", "--version"),
        ("node", "-p", f"{vitest}.version"),
        ("node", "-p", f"{effect}.version"),
        ("node", "-p", f"{bridge}.version"),
        ("node", "-p", f"{stryker}.version"),
        ("scc", "--version"),
    )


@pytest.mark.parametrize(
    ("declared", "held"),
    [(True, True), (False, False)],
    ids=["with-effect-vitest", "without-effect-vitest"],
)
def test_effect_is_held_to_its_pin_only_beside_effect_vitest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    declared: bool,
    held: bool,
) -> None:
    pins = read_pins(STANDARDS)
    effect = '{"version": "4.0.0"}\n'
    bridge = f'{{"version": "{pins.versions.get("EFFECT", "")}"}}\n'
    used = '{"@effect/vitest": "*"}' if declared else "{}"
    write(
        tmp_path,
        {
            "package.json": f'{{"devDependencies": {used}}}\n',
            "node_modules/effect/package.json": effect,
            "node_modules/@effect/vitest/package.json": bridge,
        },
    )
    monkeypatch.chdir(tmp_path)
    probes = FrozenList(
        tool
        for tool in typescript.tools(STANDARDS.as_posix(), str(tmp_path))
        if tool.pin == "EFFECT"
    )
    message = unpinned(probes, pins, STANDARDS) or ""
    assert ("is not EFFECT=" in message) is held, message


def test_a_declared_tool_that_is_not_installed_fails_naming_its_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, {"package.json": '{"devDependencies": {"vitest": "*"}}\n'})
    monkeypatch.chdir(tmp_path)
    probes = FrozenList(
        tool
        for tool in typescript.tools(STANDARDS.as_posix(), str(tmp_path))
        if tool.pin == "VITEST"
    )
    pins = read_pins(STANDARDS)
    vitest = required(pins.versions, "VITEST")
    message = unpinned(probes, pins, STANDARDS) or ""
    assert message.startswith(f"nothing is not VITEST={vitest} from ")
    install = f"npm install -D vitest@{vitest} @vitest/coverage-v8@{vitest}"
    assert message.endswith(f"install it with: {install}")
