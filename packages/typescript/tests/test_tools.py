from pathlib import Path
from re import search
from typing import Final, final

import pytest
from checks.base.values import required
from checks.cli import package_of
from checks.plan.declaration import Finished, Invocation
from checks.runtime.pins import RUNTIME, read_pins, unpinned
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
from standards_testkit import gates
from standards_testkit.helpers import STANDARDS, decode_json, present
from standards_testkit.worktrees import write
lazy from checks.base.sides import Language

from standards_typescript.gates import typescript

FIXTURE: Final = (
    STANDARDS / "packages/typescript/config/fixtures/compliant"
).as_posix()


def pins_checked(language: Language) -> FrozenList[str]:
    declared = present(package_of(language)).tools(
        STANDARDS.as_posix(), project=FIXTURE
    )
    return FrozenList(tool.pin for tool in (*RUNTIME, *declared))


def test_every_declared_tool_names_a_pin_of_tools_env() -> None:
    versions = present(read_pins(STANDARDS)).versions
    declared = typescript.tools("home", FIXTURE)
    assert all(tool.pin in versions for tool in declared)
    assert all(tool.version and tool.install for tool in declared)


@final
@record
class Versioned:
    version: str


def required_version(invocation: Invocation) -> Finished:
    *_, script = invocation.argv
    found = search(r"require\('(.+)'\)", script)
    manifest = Path(invocation.cwd, found.group(1) if found else "")
    if not manifest.is_file():
        return Finished(status=1)
    printed = decode_json(
        manifest.read_text(encoding="utf-8"), schema=Versioned
    )
    return Finished(status=0, stdout=f"{printed.version}\n".encode())


def probed(project: Path, pin: str) -> str:
    probes = FrozenList(
        tool
        for tool in typescript.tools(STANDARDS.as_posix(), str(project))
        if tool.pin == pin
    )
    shell = gates.shell(project, tools=gates.faked(required_version))
    return (
        unpinned(
            shell,
            tools=probes,
            pins=present(read_pins(STANDARDS)),
            home=STANDARDS,
        )
        or ""
    )


STRYKER: Final = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)


def test_the_run_checks_the_pins_of_every_tool() -> None:
    assert pins_checked("typescript") == (
        "UV",
        "PYTHON",
        "NODE",
        "VITEST",
        "EFFECT",
        "EFFECT",
        "STRYKER",
        "SCC",
    )


def test_the_gate_names_the_command_that_installs_each_tool() -> None:
    assert FrozenList(
        tool.install for tool in typescript.tools("/s", FIXTURE)
    ) == (
        "nvm install {}, or another way to put Node {} on PATH",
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
        tool.version for tool in typescript.tools("/s", FIXTURE)
    ) == (
        ("node", "--version"),
        ("node", "-p", f"{vitest}.version"),
        ("node", "-p", f"{effect}.version"),
        ("node", "-p", f"{bridge}.version"),
        ("node", "-p", f"{stryker}.version"),
        ("scc", "--version"),
    )


@pytest.mark.parametrize(
    ("declared", "held"),
    FrozenList(((True, True), (False, False))),
    ids=FrozenList(("with-effect-vitest", "without-effect-vitest")),
)
def test_effect_is_held_to_its_pin_only_beside_effect_vitest(
    tmp_path: Path, *, declared: bool, held: bool
) -> None:
    pins = present(read_pins(STANDARDS))
    effect = '{"version": "4.0.0"}\n'
    bridge = f'{{"version": "{pins.versions.get("EFFECT", "")}"}}\n'
    used = '{"@effect/vitest": "*"}' if declared else "{}"
    write(
        tmp_path,
        files=FrozenOrderedDict({
            "package.json": f'{{"devDependencies": {used}}}\n',
            "node_modules/effect/package.json": effect,
            "node_modules/@effect/vitest/package.json": bridge,
        }),
    )
    message = probed(tmp_path, "EFFECT")
    assert ("is not EFFECT=" in message) is held, message


def test_a_declared_tool_that_is_not_installed_fails_naming_its_install(
    tmp_path: Path,
) -> None:
    write(
        tmp_path,
        files=FrozenOrderedDict({
            "package.json": '{"devDependencies": {"vitest": "*"}}\n'
        }),
    )
    vitest = required(present(read_pins(STANDARDS)).versions, key="VITEST")
    message = probed(tmp_path, "VITEST")
    assert message.startswith(f"nothing is not VITEST={vitest} from ")
    install = f"npm install -D vitest@{vitest} @vitest/coverage-v8@{vitest}"
    assert message.endswith(f"install it with: {install}")
