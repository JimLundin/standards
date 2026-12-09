from dataclasses import dataclass
from json import dumps
from pathlib import PurePosixPath
from typing import Literal, NotRequired, TypedDict, final
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.schema import JsonValue, Malformed, valid
from checks.base.values import Outcome, absolute, listing, normalized
from standards_runtime.ordered import FrozenList, FrozenOrderedSet, OrderedSet


class CompilerOptions(TypedDict, extra_items=JsonValue):
    typeRoots: Sequence[str]


class MergedConfig(TypedDict, extra_items=JsonValue):
    extends: Sequence[str]
    compilerOptions: CompilerOptions


class Rule(TypedDict, extra_items=JsonValue):
    name: str
    options: NotRequired[JsonValue]


class FileRules(TypedDict, extra_items=JsonValue):
    file_paths: Sequence[str]
    rules: Sequence[Rule]


class HeadlessPayload(TypedDict, extra_items=JsonValue):
    version: Literal[2]
    configs: Sequence[FileRules]
    source_overrides: Mapping[str, str] | None


def merged(
    project_config: str, *, standard_config: str, type_roots: str
) -> str:
    config: MergedConfig = {
        "extends": [project_config, standard_config],
        "compilerOptions": {"typeRoots": [type_roots]},
    }
    return dumps(config)


class ResolvedConfig(TypedDict, extra_items=JsonValue):
    files: NotRequired[Sequence[str]]


@final
@dataclass(frozen=True, slots=True)
class Overlay:
    merged_path: str
    merged: MergedConfig | Malformed
    original: str
    included: str
    resolved: ResolvedConfig | Malformed
    cwd: str


@final
@dataclass(frozen=True, slots=True)
class Launch:
    binary: str
    merged: str
    included: str
    resolved: str


def with_files(
    scope: FileRules, *, files: Sequence[str]
) -> FrozenList[FileRules]:
    return (
        FrozenList(({**scope, "file_paths": files},)) if files else FrozenList()
    )


def scoped(
    scope: FileRules, *, root_files: OrderedSet[str], cwd: str, root: bool
) -> FrozenList[FileRules]:
    return with_files(
        scope,
        files=FrozenList(
            file
            for file in scope.get("file_paths")
            if (normalized(absolute(file, cwd=cwd)) in root_files) == root
        ),
    )


def partition(
    payload: HeadlessPayload, *, root_files: OrderedSet[str], cwd: str
) -> tuple[FrozenList[FileRules], FrozenList[FileRules]]:
    configs = payload.get("configs")
    return (
        FrozenList(
            rules
            for scope in configs
            for rules in scoped(
                scope, root_files=root_files, cwd=cwd, root=True
            )
        ),
        FrozenList(
            rules
            for scope in configs
            for rules in scoped(
                scope, root_files=root_files, cwd=cwd, root=False
            )
        ),
    )


def overrides_for_root(
    config: MergedConfig,
    *,
    project_config: str,
    program: Sequence[FileRules],
    configured_files: Sequence[str],
) -> Mapping[str, str]:
    directory = PurePosixPath(project_config).parent
    linted = FrozenOrderedSet(
        normalized(absolute(path, cwd=directory.as_posix()))
        for scope in program
        for path in scope.get("file_paths")
    )
    redirect = dumps({"files": [], "references": [{"path": project_config}]})
    parents = FrozenOrderedSet(PurePosixPath(path).parent for path in linted)
    return {
        **{
            (parent / "tsconfig.json").as_posix(): redirect
            for parent in parents
            if parent != directory and parent.is_relative_to(directory)
        },
        project_config: dumps({
            **config,
            "include": [],
            "files": FrozenList(FrozenOrderedSet((*configured_files, *linted))),
        }),
    }


def declared_roots(given: Overlay) -> FrozenList[str]:
    config = valid(given.resolved)
    directory = PurePosixPath(normalized(given.merged_path)).parent.as_posix()
    return FrozenList(
        normalized(absolute(file, cwd=directory))
        for file in config.get("files", ())
    )


def scoped_payloads(
    payload: HeadlessPayload,
    *,
    config: MergedConfig,
    project_config: str,
    given: Overlay,
) -> Iterator[HeadlessPayload]:
    root_files = FrozenOrderedSet(
        normalized(file) for file in given.included.splitlines()
    )
    root, other = partition(payload, root_files=root_files, cwd=given.cwd)
    if root:
        files = declared_roots(given)
        yield {
            **payload,
            "configs": root,
            "source_overrides": {
                **(payload.get("source_overrides") or {}),
                **overrides_for_root(
                    config,
                    project_config=project_config,
                    program=root,
                    configured_files=files,
                ),
            },
        }
    if other:
        yield {**payload, "configs": other}


def overlay(
    given: Overlay, *, headless: HeadlessPayload | Malformed
) -> Outcome:
    config = valid(given.merged)
    extended_config, standard_config = config.get("extends")
    project_config = normalized(extended_config)
    payload = valid(headless)

    original_in_project_directory = (
        project_config.removesuffix(".json") + ".standards-original.json"
    )
    merged_config: MergedConfig = {
        **config,
        "extends": [original_in_project_directory, standard_config],
    }
    overrides = {
        **(payload.get("source_overrides") or {}),
        project_config: dumps(merged_config),
        original_in_project_directory: given.original,
    }
    updated: HeadlessPayload = {**payload, "source_overrides": overrides}
    return listing(
        FrozenList(
            dumps(part)
            for part in scoped_payloads(
                updated,
                config=merged_config,
                project_config=project_config,
                given=given,
            )
        )
    )
