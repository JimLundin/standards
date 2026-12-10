from json import dumps
from pathlib import PurePosixPath
from typing import Literal, NotRequired, TypedDict, final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import EMPTY_MAPPING, JsonValue, Malformed, valid
from checks.base.values import Outcome, absolute, listing, normalized
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result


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
    return encoded(
        FrozenOrderedDict({
            "extends": (project_config, standard_config),
            "compilerOptions": FrozenOrderedDict({"typeRoots": (type_roots,)}),
        })
    )


def encoded(document: Mapping[str, object]) -> str:
    return dumps(document, default=dict)


class ResolvedConfig(TypedDict, extra_items=JsonValue):
    files: NotRequired[Sequence[str]]


@final
@record
class Overlay:
    merged_path: str
    merged: MergedConfig | Malformed
    original: str
    included: str
    resolved: ResolvedConfig | Malformed
    cwd: str


@final
@record
class Launch:
    binary: str
    merged: str
    included: str
    resolved: str


@final
@record
class Scope:
    rules: FileRules
    files: FrozenList[str]

    def document(self) -> FrozenOrderedDict[str, object]:
        return FrozenOrderedDict({**self.rules, "file_paths": self.files})


def scoped(
    rules: FileRules, *, root_files: OrderedSet[str], cwd: str, root: bool
) -> FrozenList[Scope]:
    files = FrozenList(
        file
        for file in rules.get("file_paths")
        if (normalized(absolute(file, cwd=cwd)) in root_files) == root
    )
    return (
        FrozenList((Scope(rules=rules, files=files),))
        if files
        else FrozenList()
    )


def partition(
    payload: HeadlessPayload, *, root_files: OrderedSet[str], cwd: str
) -> tuple[FrozenList[Scope], FrozenList[Scope]]:
    configs = payload.get("configs")
    return (
        FrozenList(
            found
            for rules in configs
            for found in scoped(
                rules, root_files=root_files, cwd=cwd, root=True
            )
        ),
        FrozenList(
            found
            for rules in configs
            for found in scoped(
                rules, root_files=root_files, cwd=cwd, root=False
            )
        ),
    )


def overrides_for_root(
    config: Mapping[str, object],
    *,
    project_config: str,
    program: Sequence[Scope],
    configured_files: Sequence[str],
) -> FrozenOrderedDict[str, str]:
    directory = PurePosixPath(project_config).parent
    linted = FrozenOrderedSet(
        normalized(absolute(path, cwd=directory.as_posix()))
        for scope in program
        for path in scope.files
    )
    redirect = encoded(
        FrozenOrderedDict({
            "files": (),
            "references": (FrozenOrderedDict({"path": project_config}),),
        })
    )
    parents = FrozenOrderedSet(PurePosixPath(path).parent for path in linted)
    redirects = FrozenOrderedDict(
        ((parent / "tsconfig.json").as_posix(), redirect)
        for parent in parents
        if parent != directory and parent.is_relative_to(directory)
    )
    listed = FrozenOrderedDict({
        **config,
        "include": (),
        "files": FrozenList(FrozenOrderedSet((*configured_files, *linted))),
    })
    return redirects | FrozenOrderedDict({project_config: encoded(listed)})


def declared_roots(given: Overlay) -> Result[FrozenList[str], Malformed]:
    config = valid(given.resolved)
    if isinstance(config, Err):
        return config
    directory = PurePosixPath(normalized(given.merged_path)).parent.as_posix()
    return Ok(
        value=FrozenList(
            normalized(absolute(file, cwd=directory))
            for file in config.value.get("files", ())
        )
    )


def documents(
    scopes: Sequence[Scope],
) -> FrozenList[FrozenOrderedDict[str, object]]:
    return FrozenList(scope.document() for scope in scopes)


def scoped_payloads(
    payload: HeadlessPayload,
    *,
    overrides: Mapping[str, str],
    config: Mapping[str, object],
    project_config: str,
    given: Overlay,
) -> Result[FrozenList[FrozenOrderedDict[str, object]], Malformed]:
    root_files = FrozenOrderedSet(
        normalized(file) for file in given.included.splitlines()
    )
    root, other = partition(payload, root_files=root_files, cwd=given.cwd)
    others: FrozenList[FrozenOrderedDict[str, object]] = FrozenList(
        (
            FrozenOrderedDict({
                **payload,
                "configs": documents(other),
                "source_overrides": overrides,
            }),
        )
        if other
        else ()
    )
    if not root:
        return Ok(value=others)
    files = declared_roots(given)
    if isinstance(files, Err):
        return files
    scoped: FrozenOrderedDict[str, object] = FrozenOrderedDict({
        **payload,
        "configs": documents(root),
        "source_overrides": FrozenOrderedDict({
            **overrides,
            **overrides_for_root(
                config,
                project_config=project_config,
                program=root,
                configured_files=files.value,
            ),
        }),
    })
    return Ok(value=FrozenList((scoped, *others)))


def overlay(
    given: Overlay, *, headless: HeadlessPayload | Malformed
) -> Result[Outcome, Malformed]:
    merged = valid(given.merged)
    if isinstance(merged, Err):
        return merged
    config = merged.value
    extended_config, standard_config = config.get("extends")
    project_config = normalized(extended_config)
    checked = valid(headless)
    if isinstance(checked, Err):
        return checked
    payload = checked.value

    original_in_project_directory = (
        project_config.removesuffix(".json") + ".standards-original.json"
    )
    merged_config = FrozenOrderedDict({
        **config,
        "extends": (original_in_project_directory, standard_config),
    })
    overrides = FrozenOrderedDict({
        **(payload.get("source_overrides") or EMPTY_MAPPING),
        project_config: encoded(merged_config),
        original_in_project_directory: given.original,
    })
    parts = scoped_payloads(
        payload,
        overrides=overrides,
        config=merged_config,
        project_config=project_config,
        given=given,
    )
    if isinstance(parts, Err):
        return parts
    return Ok(value=listing(FrozenList(map(encoded, parts.value))))
