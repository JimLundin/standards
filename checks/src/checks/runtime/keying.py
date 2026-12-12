from dataclasses import replace
from pathlib import Path
from typing import Final, final
lazy from collections.abc import Iterator, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
from std.result import Err, Ok, Result

from checks.base.exceptions import EXCEPTIONS
from checks.base.git_index import project_entries, tracked_only
from checks.base.imports import Module, importable, scanned, source
from checks.base.modules import module_name
from checks.base.sides import side_of
from checks.base.values import any_match
from checks.plan import digests
from checks.plan.command_checks import CHECKS_TOML, load, nameable
from checks.plan.declaration import Context
from checks.plan.keys import GENERATED, Facts, claimed, filed, keys, modules_of
from checks.plan.selection import Project, chosen_checks
from checks.runtime.git import untracked, worktree
from checks.runtime.schemas import decode_checks, decode_exceptions
lazy from checks.base.git_index import Entry, File, GitFailure
lazy from checks.base.modules import ModuleName
lazy from checks.base.sides import Languages
lazy from checks.plan.declaration import Check
lazy from checks.runtime.package import Package, Run

CORE: Final = "checks"
PACKAGES: Final = "packages"
RUNNER: Final = module_name("checks.runtime.runner")


@final
@record
class Declared:
    toolchain: str
    checks: FrozenList[Check]


@final
@record
class Keyed:
    project: Project
    keys: FrozenOrderedDict[tuple[str, str], str]
    errors: FrozenList[str]
    unkeyed: GitFailure | None = None


def read(folder: str, *, name: str) -> str | None:
    path = Path(folder, name)
    if not path.is_file():
        return None
    return path.read_bytes().decode().replace("\r\n", "\n")


@final
@record
class Standards:
    fingerprint: str
    code: digests.Code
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
    for module in project_modules(folder, entries=project_entries(taken)):
        _ = scanned(module.text)


def project_tests(
    entries: Sequence[Entry], *, languages: Languages
) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        entry.path
        for entry in entries
        if side_of(entry.path, languages=languages) == "tests"
    )


def package_modules(package: Package) -> Iterator[ModuleName]:
    for found in (
        package.tools,
        package.checks,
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
        digests.fingerprint(
            FrozenList(
                file for file in files if not any_match(file.path, globs=globs)
            )
        ),
        config,
    )


def standards_of(
    run: Run, *, context: Context
) -> Result[Standards, GitFailure]:
    found = tracked_only(worktree(run.home))
    if isinstance(found, Err):
        return found
    owned = digests.owned(
        (CORE, f"{PACKAGES}/{run.package.language}"),
        files=filed(project_entries(found)),
    )
    inside = project_entries(context.snapshot)
    fingerprint, config = config_split(owned.files, globs=run.package.config)
    return Ok(
        Standards(
            fingerprint=fingerprint,
            code=digests.code(
                standard_modules(run.home, found=owned.modules),
                project=project_modules(run.project, entries=inside),
                tests=project_tests(inside, languages=context.languages),
                always=(RUNNER,),
            ),
            config=config,
        )
    )


def context_of(run: Run) -> Context:
    return Context(
        project=run.project,
        standards=run.home,
        pins=run.pins,
        snapshot=worktree(run.project),
        logs=run.logs,
        tools=run.tools,
        environment=run.environment,
        languages=run.languages,
    )


def declared(run: Run, *, context: Context) -> Declared:
    return Declared(
        toolchain=run.package.toolchain(context),
        checks=run.package.checks(context),
    )


def keyed(run: Run, *, declared: Declared, context: Context) -> Keyed:
    language = run.package.language
    keying = replace(context, snapshot=tracked_only(context.snapshot))
    packages = run.package.packages(keying)
    declared_checks = (
        None
        if untracked(run.project, name=CHECKS_TOML)
        else read(run.project, name=CHECKS_TOML)
    )
    command_checks = load(
        decode_checks(declared_checks) if declared_checks is not None else None,
        language=language,
        packages=nameable(
            FrozenList(packages), named=run.package.command_check_packages
        ),
    )
    project = Project(
        language=language,
        members=FrozenList(packages),
        command_checks=command_checks,
        context=context,
    )
    unkeyed = FrozenOrderedDict[tuple[str, str], str]()
    generated = run.package.generated(keying)
    if generated is None:
        return Keyed(
            project=project, keys=unkeyed, errors=FrozenList((GENERATED,))
        )
    found_standards = (
        context.snapshot
        if isinstance(context.snapshot, Err)
        else standards_of(run, context=keying)
    )
    if isinstance(found_standards, Err):
        return Keyed(
            project=project,
            keys=unkeyed,
            errors=FrozenList(),
            unkeyed=found_standards.error,
        )
    standards = found_standards.value
    exceptions = (
        None
        if untracked(run.project, name=EXCEPTIONS)
        else read(run.project, name=EXCEPTIONS)
    )
    facts = Facts(
        language=language,
        standards=standards.fingerprint,
        toolchain=declared.toolchain,
        generated=generated,
        packages=packages,
        exceptions=decode_exceptions(exceptions)
        if exceptions is not None
        else None,
        code=standards.code,
        language_modules=FrozenList(package_modules(run.package)),
        claimed=claimed(keying),
        config=standards.config,
    )
    found = keys(
        facts,
        context=keying,
        declared=chosen_checks(run.selection, checks=declared.checks),
        command_checks=command_checks,
    )
    return Keyed(project=project, keys=found.keys, errors=found.errors)
