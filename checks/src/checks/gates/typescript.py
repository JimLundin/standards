from ordered import FrozenList

from checks.gates.shared import SCC
from checks.plan.tools import Tool
lazy from checks.plan.arguments import Tier

EFFECT = "npm install effect@{} && npm install -D @effect/vitest@{}"
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)


def manifest(package: str) -> str:
    return f"require('./node_modules/{package}/package.json')"


def installed(pin: str, script: str, install: str, tier: Tier) -> Tool:
    return Tool(pin, FrozenList(("node", "-p", script)), install, tier)


def tools(standards: str) -> FrozenList[Tool]:
    measure = f"{standards}/typescript/measure"
    return FrozenList((
        Tool(
            "NODE",
            FrozenList(("node", "--version")),
            "nvm install {}, or another way to put Node {} on PATH",
        ),
        Tool(
            "TS_MEASURE",
            FrozenList(("typescript-measure", "--version")),
            f"npm ci --prefix {measure} && npm install -g {measure}",
        ),
        installed(
            "VITEST",
            f"{manifest('vitest')}.version",
            "npm install -D vitest@{} @vitest/coverage-v8@{}",
            "step",
        ),
        installed(
            "EFFECT",
            f"{manifest('@effect/vitest')} && {manifest('effect')}.version",
            EFFECT,
            "step",
        ),
        installed(
            "EFFECT", f"{manifest('@effect/vitest')}.version", EFFECT, "step"
        ),
        installed(
            "STRYKER",
            f"{manifest('@stryker-mutator/core')}.version",
            STRYKER,
            "release",
        ),
        SCC,
    ))
