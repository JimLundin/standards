import json
from typing import Literal, NotRequired, TypedDict
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList

from checks.core.decoding import JsonValue, decode_json
from checks.core.values import Inputs, Outcome, Request, listing, required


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


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList(arguments), stdin=True)


def overlay(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    path, source = arguments
    config = decode_json(required(inputs.texts, path), MergedConfig)
    project_config, standard_config = config.get("extends")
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
    return listing((json.dumps(updated),))
