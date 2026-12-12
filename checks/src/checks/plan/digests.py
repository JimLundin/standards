from dataclasses import field
from hashlib import sha256
from json import dumps
from pathlib import PurePosixPath
from typing import Final, final
lazy from collections.abc import Container, Mapping, Sequence

from std.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from std.record import record

from checks.base.imports import edges_of, importable, parsings, paths_of
from checks.base.sides import OTHER, Languages, Side, side_of
from checks.base.values import any_match, reach
lazy from checks.base.git_index import File
lazy from checks.base.globs import Glob
lazy from checks.base.imports import Module
lazy from checks.base.modules import ModuleName
lazy from checks.plan.command_checks import CommandCheck

VERSION: Final = "1"
PROJECT: Final = "."
SOURCE_CANDIDATE: Final = "@sources"
SHA1_OBJECT_NAME_LENGTH: Final = 40
READ_BY_NO_CHECK: Final = FrozenList((
    "**/*.md",
    "docs/**",
    "**/LICENSE*",
    "**/COPYING*",
    ".github/**",
))


@final
@record
class Context:
    language: str
    standards: str
    toolchain: str
    tools: Mapping[str, str] = field(
        default_factory=FrozenOrderedDict[str, str]
    )
    input_key: str = ""
    code: str = ""


@final
@record
class Code:
    modules: FrozenOrderedDict[str, str] = field(
        default_factory=FrozenOrderedDict[str, str]
    )
    names: FrozenOrderedDict[ModuleName, str] = field(
        default_factory=FrozenOrderedDict[ModuleName, str]
    )
    imports: FrozenOrderedDict[str, FrozenList[str]] = field(
        default_factory=FrozenOrderedDict[str, FrozenList[str]]
    )
    always: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet[str])
    runner: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet[str])


def digest(fields: Sequence[str]) -> str:
    return sha256(dumps(FrozenList((VERSION, *fields))).encode()).hexdigest()


def key(context: Context, *, check: str, scope: str, inputs: str) -> str:
    tool = FrozenList(
        version for name, version in context.tools.items() if name == check
    )
    fields = (context.language, check, scope, context.standards)
    extra = (context.input_key,) if context.input_key else ()
    code = (f"code {context.code}",) if context.code else ()
    return digest((*fields, context.toolchain, *tool, inputs, *extra, *code))[
        :SHA1_OBJECT_NAME_LENGTH
    ]


@final
@record
class Owned:
    files: FrozenList[File]
    modules: FrozenList[tuple[File, str]]


def owner(folders: Sequence[str], *, path: str) -> str | None:
    return next(
        (folder for folder in folders if path.startswith(f"{folder}/")), None
    )


def in_src(folder: str, *, path: str) -> bool:
    return path.startswith(f"{folder}/src/") and importable(path)


def owned(folders: Sequence[str], *, files: Sequence[File]) -> Owned:
    found = FrozenList(
        (file, folder)
        for file in files
        if (folder := owner(folders, path=file.path)) is not None
    )
    return Owned(
        files=FrozenList(
            file
            for file, folder in found
            if not in_src(folder, path=file.path)
            and not file.path.startswith(f"{folder}/tests/")
        ),
        modules=FrozenList(
            (file, file.path.removeprefix(f"{folder}/"))
            for file, folder in found
            if in_src(folder, path=file.path)
        ),
    )


def code(
    standards: Mapping[Module, str],
    *,
    project: Sequence[Module],
    tests: Container[str],
    always: Sequence[ModuleName],
) -> Code:
    modules = FrozenList((*standards, *project))
    found = parsings(modules)
    imports = edges_of(modules, found=found)
    names = paths_of(FrozenList(standards))
    unbounded = any(
        (parsing := found.get(module.path)) is None or parsing.dynamic
        for module in project
        if module.path in tests
    )
    runner = FrozenOrderedSet(
        path for name in always if (path := names.get(name)) is not None
    )
    starts = FrozenOrderedSet((*(module.path for module in project), *runner))
    return Code(
        modules=FrozenOrderedDict(
            (module.path, blob) for module, blob in standards.items()
        ),
        names=names,
        imports=imports,
        always=FrozenOrderedSet(module.path for module in standards)
        if unbounded
        else reach(starts, edges=imports),
        runner=reach(runner, edges=imports),
    )


def code_inputs(
    code: Code, *, names: Sequence[ModuleName], always: OrderedSet[str]
) -> str:
    if not code.modules:
        return ""
    roots = FrozenOrderedSet(
        path for name in names if (path := code.names.get(name)) is not None
    )
    reached = reach(always | roots, edges=code.imports)
    return digest(
        FrozenList(
            f"{blob} {path}"
            for path, blob in code.modules.items()
            if path in reached
        )
    )


def fingerprint(files: Sequence[File]) -> str:
    return digest(FrozenList(f"{file.blob} {file.path}" for file in files))


def read_by_globs(files: Sequence[File], *, globs: Sequence[str]) -> str:
    return fingerprint(
        FrozenList(file for file in files if any_match(file.path, globs=globs))
    )


def owned_by(
    files: Sequence[File], *, owners: Mapping[str, str], name: str
) -> FrozenList[File]:
    return FrozenList(
        file for file in files if owners.get(file.path, "") == name
    )


def package_inputs(
    files: Sequence[File],
    *,
    owners: Mapping[str, str],
    edges: Mapping[str, Sequence[str]],
    excluded: Container[str],
) -> FrozenOrderedDict[str, str]:
    common = fingerprint(
        FrozenList(
            file
            for file in owned_by(files, owners=owners, name="")
            if not any_match(file.path, globs=READ_BY_NO_CHECK)
            and file.path not in excluded
        )
    )
    return FrozenOrderedDict(
        (
            name,
            digest((
                common,
                *(
                    fingerprint(owned_by(files, owners=owners, name=reached))
                    for reached in reach(FrozenOrderedSet((name,)), edges=edges)
                ),
            )),
        )
        for name in edges
    )


def command_check_inputs(
    check: CommandCheck,
    *,
    files: Sequence[File],
    packages: Mapping[str, str],
    tools: Sequence[str],
) -> str:
    if not check.paths and not check.packages:
        return digest((fingerprint(files), *tools))
    return digest((
        read_by_globs(files, globs=(*check.owns, *check.paths)),
        *(
            inputs
            for name, inputs in packages.items()
            if name in check.packages
        ),
        *tools,
    ))


def belongs(
    path: str, *, excluded: Side, shared: Sequence[Glob], languages: Languages
) -> bool:
    return side_of(path, languages=languages) != excluded or any(
        glob.matches(PurePosixPath(path)) for glob in shared
    )


def project_inputs(
    files: Sequence[File],
    *,
    side: Side | None,
    shared: Sequence[Glob],
    languages: Languages,
) -> str:
    excluded = OTHER.get(side) if side is not None else None
    if excluded is None:
        return fingerprint(files)
    return fingerprint(
        FrozenList(
            file
            for file in files
            if belongs(
                file.path, excluded=excluded, shared=shared, languages=languages
            )
        )
    )


def module_inputs(
    files: Sequence[File],
    *,
    names: Container[str],
    reached: Mapping[str, Sequence[str]],
) -> FrozenOrderedDict[str, str]:
    modules = FrozenOrderedDict(
        (file.path, file.blob) for file in files if file.path in names
    )
    taken = FrozenOrderedSet((*modules, *reached))
    shared = fingerprint(
        FrozenList(
            file
            for file in files
            if file.path not in taken
            and not any_match(file.path, globs=READ_BY_NO_CHECK)
        )
    )
    return FrozenOrderedDict(
        (
            path,
            digest((
                shared,
                blob,
                fingerprint(
                    FrozenList(
                        file
                        for file in files
                        if file.path in reached.get(path, ())
                        or (
                            file.path not in modules
                            and path in reached.get(file.path, ())
                        )
                    )
                ),
            )),
        )
        for path, blob in modules.items()
    )
