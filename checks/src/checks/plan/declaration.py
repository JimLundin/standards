from dataclasses import dataclass, field
from typing import Literal
lazy from collections.abc import Callable

from ordered import FrozenList, FrozenOrderedDict

lazy from checks.base.sides import Side
lazy from checks.plan.results import Finding, Tier

type Scope = Literal["project", "packages"]
type Fingerprint = Callable[[Context], str | None]
type Probe = Callable[[Context], bool]
type Step = Callable[[Context, FrozenList[str]], Verdict]


@dataclass(frozen=True, slots=True)
class Context:
    project: str
    standards: str
    pins: FrozenOrderedDict[str, str]


@dataclass(frozen=True, slots=True)
class Command:
    argv: FrozenList[str]
    env: FrozenOrderedDict[str, str] = field(default_factory=FrozenOrderedDict)
    cwd: str = "."


@dataclass(frozen=True, slots=True)
class Verdict:
    status: Literal["passed", "failed", "flaky", "skipped"]
    reason: str | None = None
    fix: str | None = None
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    passed: FrozenList[str] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Sources:
    available: Probe


@dataclass(frozen=True, slots=True)
class Unit:
    check: str
    tier: Tier
    scope: Scope
    run: Command | Step | Verdict
    last: Tier = "release"
    tools: FrozenList[str] = field(default_factory=FrozenList)
    version: Fingerprint | None = None
    side: Side | None = None
    paths: FrozenList[str] = field(default_factory=FrozenList)
    inputs: Fingerprint | None = None
    packages: FrozenList[str] = field(default_factory=FrozenList)
    sources: Sources | None = None
