from pathlib import Path
from typing import Final, final
lazy from collections.abc import Iterator, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok

from checks.base.exceptions import EXCEPTIONS, ExceptionDocument
from checks.base.git_index import project_entries
from checks.base.imports import Module, importable, scanned, source
from checks.base.sides import side_of
from checks.base.values import any_match
from checks.plan import units
from checks.plan.declaration import Context
from checks.plan.keys import GENERATED, Facts, claimed, filed, keys, modules_of
from checks.plan.selection import Project, chosen_units
from checks.plan.suites import SUITES, SuiteDocument, load, nameable
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.git import worktree
lazy from checks.base.git_index import Entry, File
lazy from checks.plan.declaration import Unit
lazy from checks.runtime.package import Package, Run

CORE: Final = "checks"
PACKAGES: Final = "packages"
RUNNER: Final = "checks.runtime.runner"


@final
@record
class Declared:
    toolchain: str
    units: FrozenList[Unit]


@final
@record
class Keyed:
    project: Project
    keys: FrozenOrderedDict[tuple[str, str], str]
    errors: FrozenList[str]


def read(folder: str, *, name: str) -> str | None:
    path = Path(folder, name)
    if not path.is_file():
        return None
    return path.read_bytes().decode().replace("\r\n", "\n")


@final
@record
class Standards:
    files: str
    code: units.Code
    config: FrozenList[File]


def text_of(root: str, *, path: str) -> str | None:
    try:
        return read(root, name=path)
    except UnicodeDecodeError:
        return None


def standard_modules(
    home: str, *, found: Sequence[tuple[File, str]]
) -> FrozenOrderedDict[Module, str]:
    return FrozenOrderedDict(
        (Module(path=file.path, origin=source(inner), text=text), file.blob)
        for file, inner in found
        if (text := text_of(home, path=file.path)) is not None
    )


def project_modules(
    folder: str, *, entries: Sequence[Entry]
) -> FrozenList[Module]:
    return FrozenList(
        Module(path=entry.path, origin=source(entry.path), text=text)
        for entry in entries
        if importable(entry.path)
        and (text := text_of(folder, path=entry.path)) is not None
    )


def warmed(folder: str) -> None:
    taken = worktree(folder)
    if isinstance(taken, Err):
        return
    for module in project_modules(folder, entries=project_entries(taken.value)):
        _ = scanned(module.text)


def project_tests(entries: Sequence[Entry]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        entry.path for entry in entries if side_of(entry.path) == "tests"
    )


def gate_modules(package: Package) -> Iterator[str]:
    for found in (
        package.tools,
        package.units,
        package.toolchain,
        package.packages,
        package.generated,
        package.unready,
    ):
        yield from modules_of(found)


def config_split(
    files: Sequence[File], *, globs: Sequence[str]
) -> tuple[str, FrozenList[File]]:
    config = FrozenList(
        file for file in files if any_match(file.path, globs=globs)
    )
    return (
        units.fingerprint(
            FrozenList(
                file for file in files if not any_match(file.path, globs=globs)
            )
        ),
        config,
    )


def standards_of(run: Run, *, context: Context) -> Standards | None:
    found = worktree(run.home)
    if isinstance(found, Err):
        return None
    owned = units.owned(
        (CORE, f"{PACKAGES}/{run.package.language}"),
        files=filed(project_entries(found.value)),
    )
    inside = project_entries(context.snapshot)
    files, config = config_split(owned.files, globs=run.package.config)
    return Standards(
        files=files,
        code=units.code(
            standard_modules(run.home, found=owned.modules),
            project=project_modules(run.project, entries=inside),
            tests=project_tests(inside),
            always=(RUNNER,),
        ),
        config=config,
    )


def context_of(run: Run) -> Context:
    taken = worktree(run.project)
    return Context(
        project=run.project,
        standards=run.home,
        pins=run.pins,
        snapshot=taken.value if isinstance(taken, Ok) else None,
        logs=run.logs,
        tools=run.tools,
        environment=run.environment,
    )


def declared(run: Run, *, context: Context) -> Declared:
    return Declared(
        toolchain=run.package.toolchain(context),
        units=run.package.units(context),
    )


def keyed(run: Run, *, declared: Declared, context: Context) -> Keyed:
    language = run.package.language
    packages = run.package.packages(context)
    suites = load(
        optional(
            decode_toml,
            text=read(run.project, name=SUITES),
            schema=SuiteDocument,
        ),
        language=language,
        packages=nameable(
            FrozenList(packages), named=run.package.suite_packages
        ),
    )
    project = Project(
        language=language,
        members=FrozenList(packages),
        suites=suites,
        context=context,
    )
    unkeyed = FrozenOrderedDict[tuple[str, str], str]()
    generated = run.package.generated(context)
    if generated is None:
        return Keyed(
            project=project, keys=unkeyed, errors=FrozenList((GENERATED,))
        )
    standards = standards_of(run, context=context)
    if standards is None:
        return Keyed(project=project, keys=unkeyed, errors=FrozenList())
    facts = Facts(
        language=language,
        standards=standards.files,
        toolchain=declared.toolchain,
        generated=generated,
        packages=packages,
        exceptions=optional(
            decode_toml,
            text=read(run.project, name=EXCEPTIONS),
            schema=ExceptionDocument,
        ),
        code=standards.code,
        gate=FrozenList(gate_modules(run.package)),
        claimed=claimed(context),
        config=standards.config,
    )
    found = keys(
        facts,
        context=context,
        declared=chosen_units(run.selection, units=declared.units),
        suites=suites,
    )
    return Keyed(project=project, keys=found.keys, errors=found.errors)
