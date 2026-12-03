import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.core.values import (
    Inputs,
    InvalidInputError,
    Outcome,
    Request,
    Schema,
    Wanted,
    absolute,
    accepted,
    listing,
    normalized,
    required,
    sought,
)
lazy from checks.core.schema import JsonValue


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


def merged_request(_arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request()


def merged(arguments: Sequence[str], _inputs: Inputs) -> Outcome:
    project_config, standard_config, type_roots = arguments
    config: MergedConfig = {
        "extends": [project_config, standard_config],
        "compilerOptions": {"typeRoots": [type_roots]},
    }
    return listing((json.dumps(config),))


class ResolvedConfig(TypedDict):
    files: NotRequired[Sequence[str]]


@dataclass(frozen=True, slots=True)
class ScopeInputs:
    merged_path: str
    included: str
    resolved: str


def compiler_scope(
    config: str, included: str | None, resolved: str | None
) -> ScopeInputs | None:
    if included and resolved:
        return ScopeInputs(
            merged_path=config, included=included, resolved=resolved
        )
    if included or resolved:
        message = "Compiler scope requires both the included files and resolved config"
        raise InvalidInputError(message)
    return None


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


def declared_roots(
    merged_path: str, resolved_path: str, inputs: Inputs
) -> FrozenList[str]:
    config = accepted(
        inputs.records, RESOLVED_CONFIG, required(inputs.texts, resolved_path)
    )
    directory = PurePosixPath(normalized(merged_path)).parent.as_posix()
    return FrozenList(
        normalized(absolute(file, directory))
        for file in config.get("files", ())
    )


def scoped_payloads(
    payload: HeadlessPayload,
    config: MergedConfig,
    project_config: str,
    scope: ScopeInputs,
    inputs: Inputs,
) -> Iterator[HeadlessPayload]:
    root_files = FrozenOrderedSet(
        normalized(file)
        for file in required(inputs.texts, scope.included).splitlines()
    )
    root, other = partition(payload, root_files, inputs.cwd)
    if root:
        files = declared_roots(scope.merged_path, scope.resolved, inputs)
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


MERGED_CONFIG: Schema[MergedConfig] = Schema("MergedConfig")
HEADLESS_PAYLOAD: Schema[HeadlessPayload] = Schema("HeadlessPayload")
RESOLVED_CONFIG: Schema[ResolvedConfig] = Schema("ResolvedConfig")


def overlay_wanted(
    path: str, scope: ScopeInputs | None, inputs: Inputs
) -> FrozenList[Wanted]:
    return FrozenList((
        sought(inputs, MERGED_CONFIG, path),
        Wanted(HEADLESS_PAYLOAD, inputs.stdin),
        *(
            sought(inputs, RESOLVED_CONFIG, resolved)
            for resolved in ((scope.resolved,) if scope else ())
        ),
    ))


def overlay(
    path: str, source: str, scope: ScopeInputs | None, inputs: Inputs
) -> Outcome:
    config = accepted(
        inputs.records, MERGED_CONFIG, required(inputs.texts, path)
    )
    project_config, standard_config = config.get("extends")
    project_config = normalized(project_config)
    payload = accepted(inputs.records, HEADLESS_PAYLOAD, inputs.stdin)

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
        original_in_project_directory: required(inputs.texts, source),
    }
    updated: HeadlessPayload = {**payload, "source_overrides": overrides}
    if not scope:
        return listing((json.dumps(updated),))

    return listing(
        FrozenList(
            json.dumps(part)
            for part in scoped_payloads(
                updated, merged_config, project_config, scope, inputs
            )
        )
    )
