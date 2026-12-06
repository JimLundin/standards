import hashlib
import json
import re
from dataclasses import dataclass, field
lazy from collections.abc import Container, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.sides import OTHER, Side, side_of
from checks.base.values import any_match, reach, required
lazy from checks.base.git_index import File
lazy from checks.plan.suites import Trigger

VERSION = "1"
PROJECT = "."
SOURCE_CANDIDATE = "@sources"
SHA1_OBJECT_NAME_LENGTH = 40
PIN = re.compile(r"^([A-Z_]+)=(.*)$", re.MULTILINE)
READ_BY_NO_CHECK = FrozenList((
    "**/*.md",
    "docs/**",
    "**/LICENSE*",
    "**/COPYING*",
    ".github/**",
))


@dataclass(frozen=True, slots=True)
class Context:
    language: str
    standards: str
    toolchain: str
    tools: Mapping[str, str] = field(
        default_factory=FrozenOrderedDict[str, str]
    )
    input_key: str = ""


def digest(fields: Sequence[str]) -> str:
    return hashlib.sha256(json.dumps([VERSION, *fields]).encode()).hexdigest()


def key(context: Context, check: str, scope: str, inputs: str) -> str:
    tool = FrozenList(
        version for name, version in context.tools.items() if name == check
    )
    fields = (context.language, check, scope, context.standards)
    extra = (context.input_key,) if context.input_key else ()
    return digest((*fields, context.toolchain, *tool, inputs, *extra))[
        :SHA1_OBJECT_NAME_LENGTH
    ]


def fingerprint(files: Sequence[File]) -> str:
    return digest(FrozenList(f"{file.blob} {file.path}" for file in files))


def read_by_globs(files: Sequence[File], globs: Sequence[str]) -> str:
    return fingerprint(
        FrozenList(file for file in files if any_match(file.path, globs))
    )


def package_inputs(
    files: Sequence[File],
    owners: Mapping[str, str],
    edges: Mapping[str, Sequence[str]],
    excluded: Container[str],
) -> FrozenOrderedDict[str, str]:
    grouped = FrozenOrderedDict(
        (
            name,
            FrozenList(
                file for file in files if owners.get(file.path, "") == name
            ),
        )
        for name in ("", *edges)
    )
    common = fingerprint(
        FrozenList(
            file
            for file in required(grouped, "")
            if not any_match(file.path, READ_BY_NO_CHECK)
            and file.path not in excluded
        )
    )
    return FrozenOrderedDict(
        (
            name,
            digest((
                common,
                *(
                    fingerprint(required(grouped, reached))
                    for reached in reach(FrozenOrderedSet((name,)), edges)
                ),
            )),
        )
        for name in edges
    )


def pins_of(text: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(PIN.findall(text))


def suite_inputs(
    triggers: Sequence[Trigger],
    suite_owned: Sequence[str],
    files: Sequence[File],
    packages: Mapping[str, str],
    tools: Sequence[str],
) -> str:
    if any(not trigger.paths and not trigger.packages for trigger in triggers):
        return digest((fingerprint(files), *tools))
    globs = FrozenList((
        *suite_owned,
        *(glob for trigger in triggers for glob in trigger.paths),
    ))
    named = FrozenList(
        name for trigger in triggers for name in trigger.packages
    )
    return digest((
        read_by_globs(files, globs),
        *(required(packages, name) for name in named),
        *tools,
    ))


def project_inputs(
    files: Sequence[File], side: Side | None, shared: Sequence[str]
) -> str:
    excluded = next(
        (other for mine, other in OTHER.items() if mine == side), None
    )
    return fingerprint(
        FrozenList(
            file
            for file in files
            if excluded is None
            or side_of(file.path) != excluded
            or any_match(file.path, shared)
        )
    )


def module_inputs(
    files: Sequence[File],
    names: Container[str],
    reached: Mapping[str, Sequence[str]],
) -> FrozenOrderedDict[str, str]:
    modules = FrozenOrderedDict(
        (file.path, file.blob) for file in files if file.path in names
    )
    shared = fingerprint(
        FrozenList(
            file
            for file in files
            if file.path not in modules
            and file.path not in reached
            and not any_match(file.path, READ_BY_NO_CHECK)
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
                        if file.path not in modules
                        and path in reached.get(file.path, ())
                    )
                ),
            )),
        )
        for path, blob in modules.items()
    )
