from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TypedDict
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import Malformed, Recoverable, TomlValue
from checks.base.values import Outcome, summarized
from checks.plan.suites import (
    NAME,
    STRINGS,
    SUITES,
    texts,
    unknown_keys,
    unknown_problem,
)
from checks.rules.repository import part_coverage
from checks.rules.repository.part_coverage import Gated
lazy from checks.base.exceptions import Exceptions

PART_KEYS = FrozenOrderedSet(("language", "path", "checks", "toolchains"))
UNPROVEN = (
    "checks gate-all: a unit has no recorded pass; fix: gate this tree so it"
    " records them, and land on main through the merge queue"
)
REPROVE = (
    "checks gate-all: the merge queue runs no check; fix: run `checks"
    " gate-all queue` locally on this branch, push the passes with `checks"
    " push-passes`, and re-queue"
)
PART_KEY_NAMES = ", ".join(f"`{key}`" for key in PART_KEYS)


@dataclass(frozen=True, slots=True)
class Part:
    language: str
    path: str
    checks: FrozenList[str] = field(default_factory=FrozenList)
    toolchains: FrozenList[str] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Parts:
    entries: FrozenList[Part]
    problems: FrozenList[str]


class PartFields(TypedDict, total=False, extra_items=TomlValue):
    language: Recoverable[str]
    path: Recoverable[str]
    checks: Recoverable[Sequence[str]]
    toolchains: Recoverable[Sequence[str]]


class PartDocument(TypedDict, total=False, extra_items=TomlValue):
    part: Sequence[Recoverable[PartFields]]


def relative(path: str | None) -> bool:
    if path is None:
        return False
    pure = PurePosixPath(path)
    return (
        not pure.is_absolute()
        and ".." not in pure.parts
        and "\\" not in path
        and str(pure) == path
    )


def path_problems(where: str, path: str | None) -> Iterator[str]:
    if not relative(path):
        yield (
            f"{where} has no relative folder in `path`; fix: set `path` to the"
            ' folder of the part from the root, such as `path = "checks"`,'
            ' or `"."` for the root'
        )


def language_problems(
    where: str, language: str | None, languages: Sequence[str]
) -> Iterator[str]:
    if language not in languages:
        names = " or ".join(f"`{name}`" for name in languages)
        yield f"{where} has no known language; fix: set `language` to {names}"


def names(value: Sequence[str] | None) -> bool:
    found = texts(value)
    return found is not None and all(NAME.fullmatch(name) for name in found)


def list_problems(where: str, fields: PartFields) -> Iterator[str]:
    for key, value, example in (
        ("checks", fields.get("checks", ()), '`checks = ["doc-links"]`'),
        ("toolchains", fields.get("toolchains", ()), '`toolchains = ["node"]`'),
    ):
        if not names(value):
            yield (
                f"{where} {key} {STRINGS} of lowercase letters, digits and -,"
                f" such as {example}"
            )


def part_problems(
    where: str, fields: PartFields, languages: Sequence[str]
) -> Iterator[str]:
    unknown = unknown_keys(fields, PART_KEYS)
    if unknown:
        yield unknown_problem(where, unknown, PART_KEY_NAMES)
        return
    yield from language_problems(where, fields.get("language"), languages)
    yield from path_problems(where, fields.get("path"))
    yield from list_problems(where, fields)


def parse_part(fields: PartFields) -> Part:
    return Part(
        str(fields.get("language")),
        str(fields.get("path")),
        texts(fields.get("checks")) or FrozenList(),
        texts(fields.get("toolchains")) or FrozenList(),
    )


def load(
    document: PartDocument | Malformed | None, languages: Sequence[str]
) -> Parts:
    if isinstance(document, Malformed):
        problem = f"{SUITES}: {document.message}; fix: correct the TOML there"
        return Parts(FrozenList(), FrozenList((problem,)))
    data = document if document is not None else PartDocument()
    problems: FrozenList[str] = FrozenList()
    paths: FrozenList[str] = FrozenList()
    parts: FrozenList[Part] = FrozenList()
    for index, entry in enumerate(data.get("part", ())):
        fields = entry or PartFields()
        where = f"{SUITES}: part {index + 1}"
        found = FrozenList(part_problems(where, fields, languages))
        if fields.get("path") in paths:
            found += (
                (
                    f"{where} repeats the path `{fields.get('path')}`; fix:"
                    " declare each folder once"
                ),
            )
        paths += (str(fields.get("path")),)
        problems += found
        if not found:
            parts += (parse_part(fields),)
    return Parts(parts, problems)


def gate_command(part: Part, tier: str, *flags: str) -> FrozenList[str]:
    only = (f"--checks={','.join(part.checks)}",) if part.checks else ()
    return FrozenList((part.language, tier, *only, *flags, part.path))


def mutated(part: Part, *flags: str) -> FrozenList[FrozenList[str]]:
    if part.checks:
        return FrozenList()
    mutation = ("release", "--checks=mutation", "--suites=", *flags)
    return FrozenList((FrozenList(mutation),))


def proof(part: Part, run: str) -> FrozenList[FrozenList[str]]:
    match run:
        case "queue":
            steps = (
                ("step",),
                *mutated(part),
                ("step", "--verify"),
                *mutated(part, "--verify"),
            )
        case "main":
            steps = (("release",), ("release", "--verify"))
        case _:
            steps = ((run,),)
    return FrozenList(gate_command(part, *step) for step in steps)


def verifying(part: Part, run: str) -> FrozenList[FrozenList[str]]:
    return FrozenList(
        FrozenList(
            "--verify-plan" if word == "--verify" else word for word in command
        )
        for command in proof(part, run)
        if "--verify" in command
    )


def unverified(unproven: Sequence[str]) -> Outcome:
    if not unproven:
        return Outcome()
    named = (
        f"checks gate-all: no recorded pass for {unit}" for unit in unproven
    )
    return Outcome(FrozenList((*named, REPROVE)), 1)


def gate_outcome(parts: Sequence[Part], statuses: Sequence[int]) -> Outcome:
    failed = ", ".join(
        part.path
        for part, status in zip(parts, statuses, strict=True)
        if status
    )
    if not failed:
        return Outcome()
    return Outcome(FrozenList((f"checks gate-all: failed: {failed}",)), 1)


def stopped(command: Sequence[str]) -> FrozenList[str]:
    return FrozenList((UNPROVEN,) if "--verify" in command else ())


def toolchain_set(part: Part) -> str:
    return ",".join(sorted(part.toolchains))


def matrix(parts: Sequence[Part]) -> list[dict[str, object]]:
    sets = FrozenOrderedSet(toolchain_set(part) for part in parts)
    return [
        {
            "toolchains": toolchains,
            "paths": [p.path for p in parts if toolchain_set(p) == toolchains],
        }
        for toolchains in sets
    ]


def coverage(
    loaded: Parts, paths: Sequence[str], exceptions: Exceptions
) -> Outcome:
    if loaded.problems:
        return summarized(loaded.problems)
    if not loaded.entries:
        return summarized(FrozenList(), "No parts declared")
    return part_coverage.checked(
        paths,
        FrozenList(
            Gated(part.language, part.path)
            for part in loaded.entries
            if not part.checks
        ),
        exceptions,
    )
