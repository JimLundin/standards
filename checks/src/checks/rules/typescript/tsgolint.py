import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import InvalidInputError, JsonValue, Malformed, valid
from checks.base.values import Outcome, absolute, listing, normalized


class CompilerOptions(TypedDict):
    typeRoots: Sequence[str]


class MergedConfig(TypedDict):
    extends: Sequence[str]
    compilerOptions: CompilerOptions


class Rule(TypedDict):
    name: str
    options: NotRequired[JsonValue]


class FileRules(TypedDict):
    file_paths: Sequence[str]
    rules: Sequence[Rule]


class HeadlessPayload(TypedDict):
    version: Literal[2]
    configs: Sequence[FileRules]
    source_overrides: Mapping[str, str] | None
    report_syntactic: bool
    report_semantic: bool


def merged(project_config: str, standard_config: str, type_roots: str) -> str:
    config: MergedConfig = {
        "extends": [project_config, standard_config],
        "compilerOptions": {"typeRoots": [type_roots]},
    }
    return json.dumps(config)


class ResolvedConfig(TypedDict):
    files: NotRequired[Sequence[str]]


@dataclass(frozen=True, slots=True)
class Overlay:
    merged_path: str
    merged: MergedConfig | Malformed
    original: str
    included: str
    resolved: ResolvedConfig | Malformed
    cwd: str


@dataclass(frozen=True, slots=True)
class Evidence:
    included: str
    resolved: str


def compiler_scope(included: str | None, resolved: str | None) -> Evidence:
    if included and resolved:
        return Evidence(included, resolved)
    message = (
        "Compiler scope requires both the included files and resolved config"
    )
    raise InvalidInputError(message)


def with_files(scope: FileRules, files: Sequence[str]) -> FrozenList[FileRules]:
    return (
        FrozenList(({**scope, "file_paths": files},)) if files else FrozenList()
    )


def partition(
    payload: HeadlessPayload, root_files: FrozenOrderedSet[str], cwd: str
) -> tuple[FrozenList[FileRules], FrozenList[FileRules]]:
    root: FrozenList[FileRules] = FrozenList()
    other: FrozenList[FileRules] = FrozenList()
    for scope in payload.get("configs"):
        selected: list[str] = []
        separate: list[str] = []
        for file in scope.get("file_paths"):
            group = (
                selected
                if normalized(absolute(file, cwd)) in root_files
                else separate
            )
            group.append(file)
        root += with_files(scope, FrozenList(selected))
        other += with_files(scope, FrozenList(separate))
    return root, other


def overrides_for_root(
    config: MergedConfig,
    project_config: str,
    program: Sequence[FileRules],
    configured_files: Sequence[str],
) -> Mapping[str, str]:
    directory = PurePosixPath(project_config).parent
    linted = FrozenOrderedSet(
        normalized(absolute(path, directory.as_posix()))
        for scope in program
        for path in scope.get("file_paths")
    )
    redirect = json.dumps({
        "files": [],
        "references": [{"path": project_config}],
    })
    parents = FrozenOrderedSet(PurePosixPath(path).parent for path in linted)
    return {
        **{
            (parent / "tsconfig.json").as_posix(): redirect
            for parent in parents
            if parent != directory and parent.is_relative_to(directory)
        },
        project_config: json.dumps({
            **config,
            "include": [],
            "files": list(FrozenOrderedSet((*configured_files, *linted))),
        }),
    }


def declared_roots(given: Overlay) -> FrozenList[str]:
    config = valid(given.resolved)
    directory = PurePosixPath(normalized(given.merged_path)).parent.as_posix()
    return FrozenList(
        normalized(absolute(file, directory))
        for file in config.get("files", ())
    )


def scoped_payloads(
    payload: HeadlessPayload,
    config: MergedConfig,
    project_config: str,
    given: Overlay,
) -> Iterator[HeadlessPayload]:
    root_files = FrozenOrderedSet(
        normalized(file) for file in given.included.splitlines()
    )
    root, other = partition(payload, root_files, given.cwd)
    if root:
        files = declared_roots(given)
        yield {
            **payload,
            "configs": root,
            "source_overrides": {
                **(payload.get("source_overrides") or {}),
                **overrides_for_root(config, project_config, root, files),
            },
        }
    if other:
        yield {**payload, "configs": other}


def overlay(given: Overlay, headless: HeadlessPayload | Malformed) -> Outcome:
    config = valid(given.merged)
    project_config, standard_config = config.get("extends")
    project_config = normalized(project_config)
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
        project_config: json.dumps(merged_config),
        original_in_project_directory: given.original,
    }
    updated: HeadlessPayload = {**payload, "source_overrides": overrides}
    return listing(
        FrozenList(
            json.dumps(part)
            for part in scoped_payloads(
                updated, merged_config, project_config, given
            )
        )
    )
