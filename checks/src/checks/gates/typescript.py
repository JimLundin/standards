import tempfile
from hashlib import sha256
from pathlib import Path
from typing import TypedDict
lazy from collections.abc import Mapping

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import DecodeError, decode_json
from checks.base.values import required
from checks.gates.shared import SCC
from checks.plan.declaration import Verdict
from checks.plan.tools import Tool
from checks.runtime.cache import cache_root
from checks.runtime.process import appended, inherited, located, removed
lazy from checks.plan.results import Tier

EFFECT = "npm install effect@{} && npm install -D @effect/vitest@{}"
STRYKER = (
    "npm install -D @stryker-mutator/core@{} @stryker-mutator/vitest-runner@{}"
)
TOOLS = "typescript/tools"
MANIFEST = "package.json"
LOCK = "package-lock.json"
LOCKED = FrozenOrderedDict({
    "@cloudflare/oxlint-config": "CLOUDFLARE_OXLINT_CONFIG",
    "@effect/tsgo": "EFFECT_TSGO",
    "knip": "KNIP",
    "oxfmt": "OXFMT",
    "oxlint": "OXLINT",
    "oxlint-tsgolint": "OXLINT_TSGOLINT",
    "typescript": "TYPESCRIPT",
})


class LockedPackage(TypedDict, total=False):
    version: str
    dependencies: Mapping[str, str]


class ToolsLock(TypedDict):
    packages: Mapping[str, LockedPackage]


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


def tools_source(standards: str) -> Path:
    return Path(standards, TOOLS)


def lock_mismatch(lock: ToolsLock, pins: Mapping[str, str]) -> str | None:
    packages = lock.get("packages")
    root = packages.get("", LockedPackage())
    declared = root.get("dependencies", {})
    for package, name in LOCKED.items():
        pin = required(pins, name)
        resolved = packages.get(f"node_modules/{package}", LockedPackage())
        found = (declared.get(package), resolved.get("version"))
        if found != (pin, pin):
            locked = " and ".join(
                dict.fromkeys(version or "nothing" for version in found)
            )
            return f"locks {package} at {locked}, not {name}={pin}"
    return None


def unlocked(standards: str, pins: Mapping[str, str]) -> str | None:
    source = Path(standards, "tools.env")
    if missing := next((pin for pin in LOCKED.values() if pin not in pins), ""):
        return f"{source} pins no {missing}; fix: add a {missing}=version line"
    lock = tools_source(standards) / LOCK
    try:
        decoded = decode_json(lock.read_text(encoding="utf-8"), ToolsLock)
    except (OSError, DecodeError) as error:
        return f"{lock}: {error}"
    mismatch = lock_mismatch(decoded, pins)
    fix = (
        f"set the version in {TOOLS}/{MANIFEST} and run npm install"
        f" --package-lock-only --prefix {TOOLS}"
    )
    return mismatch and f"{lock} {mismatch} from {source}; fix: {fix}"


def tools_folder(standards: str) -> Path:
    lock = (tools_source(standards) / LOCK).read_bytes()
    return cache_root() / "typescript-tools" / sha256(lock).hexdigest()[:16]


def installed_tools(standards: str, log: str) -> Path | Verdict:
    folder = tools_folder(standards)
    if folder.is_dir():
        return folder
    npm = located("npm", inherited())
    if npm is None:
        return Verdict(
            "skipped", "npm not installed", "install Node, which brings npm"
        )
    folder.parent.mkdir(parents=True, exist_ok=True)
    fresh = Path(tempfile.mkdtemp(prefix=f"{folder.name}.", dir=folder.parent))
    try:
        for name in (MANIFEST, LOCK):
            source = (tools_source(standards) / name).read_bytes()
            _ = (fresh / name).write_bytes(source)
        install = (npm, "ci", "--prefix", str(fresh), "--no-audit", "--no-fund")
        if appended((*install, "--loglevel=error"), str(fresh), log):
            return Verdict("failed", f"npm ci of {TOOLS} failed")
        try:
            _ = fresh.rename(folder)
        except OSError:
            if not folder.is_dir():
                raise
    finally:
        removed(str(fresh))
    return folder
