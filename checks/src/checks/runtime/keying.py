from dataclasses import dataclass
from pathlib import Path

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.exceptions import EXCEPTIONS, ExceptionDocument
from checks.base.schema import JsonValue
from checks.plan.declaration import Context
from checks.plan.keys import GENERATED, Facts, keys
from checks.plan.selection import Project, chosen_units
from checks.plan.suites import SUITES, SuiteDocument, load
from checks.runtime.decoder import decode_jsonc, decode_toml
from checks.runtime.git import worktree
from checks.runtime.schemas import optional
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Gate, Planning, Shell, Unit
lazy from checks.plan.selection import Selection

CONFIG = "tsconfig.json"


@dataclass(frozen=True, slots=True)
class Package:
    language: Language
    plan: Planning
    runtime: Shell
    gate: Gate


@dataclass(frozen=True, slots=True)
class Run:
    package: Package
    selection: Selection
    project: str
    home: str
    pins: FrozenOrderedDict[str, str]
    logs: str
    duplication_base: str | None = None


@dataclass(frozen=True, slots=True)
class Declared:
    toolchain: str
    units: FrozenList[Unit]


@dataclass(frozen=True, slots=True)
class Keyed:
    project: Project
    keys: FrozenOrderedDict[tuple[str, str], str]
    errors: FrozenList[str]


def read(folder: str, name: str) -> str | None:
    path = Path(folder, name)
    if not path.is_file():
        return None
    return path.read_bytes().decode().replace("\r\n", "\n")


def context_of(run: Run) -> Context:
    return Context(
        run.project,
        run.home,
        run.pins,
        worktree(run.project),
        run.logs,
        run.duplication_base,
    )


def declared(run: Run, context: Context) -> Declared:
    return Declared(
        run.package.runtime.toolchain(context), run.package.gate.units(context)
    )


def keyed(run: Run, declared: Declared, context: Context) -> Keyed:
    language = run.package.language
    packages = run.package.runtime.packages(context)
    suites = load(
        optional(decode_toml, read(run.project, SUITES), SuiteDocument),
        language,
        FrozenList(packages),
        FrozenList(run.pins),
    )
    project = Project(language, FrozenList(packages), suites, context)
    unkeyed = FrozenOrderedDict[tuple[str, str], str]()
    generated = run.package.runtime.generated(context)
    if generated is None:
        return Keyed(project, unkeyed, FrozenList((GENERATED,)))
    standards = worktree(run.home)
    if standards is None:
        return Keyed(project, unkeyed, FrozenList())
    facts = Facts(
        language=language,
        tier=run.selection.tier,
        standards=standards.tree,
        toolchain=declared.toolchain,
        generated=generated,
        packages=packages,
        exceptions=optional(
            decode_toml, read(run.project, EXCEPTIONS), ExceptionDocument
        ),
        config=optional(
            decode_jsonc, read(run.project, CONFIG), dict[str, JsonValue]
        ),
    )
    found = keys(
        facts, context, chosen_units(run.selection, declared.units), suites
    )
    return Keyed(project, found.keys, found.errors)
