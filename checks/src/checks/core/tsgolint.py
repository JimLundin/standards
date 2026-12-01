import json
from pathlib import PurePosixPath
from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered import FrozenList, FrozenOrderedSet

from checks.core.decoding import JsonValue, decode_json
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    absolute,
    listing,
    normalized,
    required,
)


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


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList(path for path in arguments if path), stdin=True)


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
        files = scope.get("file_paths")
        root += with_files(
            scope,
            FrozenList(
                file
                for file in files
                if normalized(absolute(file, cwd)) in root_files
            ),
        )
        other += with_files(
            scope,
            FrozenList(
                file
                for file in files
                if normalized(absolute(file, cwd)) not in root_files
            ),
        )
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
    config = decode_json(required(inputs.texts, resolved_path), ResolvedConfig)
    directory = PurePosixPath(normalized(merged_path)).parent.as_posix()
    return FrozenList(
        normalized(absolute(file, directory))
        for file in config.get("files", ())
    )


def scoped_payloads(
    payload: HeadlessPayload,
    config: MergedConfig,
    project_config: str,
    arguments: Sequence[str],
    inputs: Inputs,
) -> Iterator[HeadlessPayload]:
    path, _, included, resolved = arguments
    root_files = FrozenOrderedSet(
        normalized(file)
        for file in required(inputs.texts, included).splitlines()
    )
    root, other = partition(payload, root_files, inputs.cwd)
    if root:
        files = declared_roots(path, resolved, inputs)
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


def overlay(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    path, source, *scope = arguments
    config = decode_json(required(inputs.texts, path), MergedConfig)
    project_config, standard_config = config.get("extends")
    project_config = normalized(project_config)
    payload = decode_json(inputs.stdin, HeadlessPayload)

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
                updated, merged_config, project_config, arguments, inputs
            )
        )
    )
