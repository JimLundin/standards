from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TypedDict
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import PARTS
from checks.base.schema import Malformed, Recoverable, TomlValue
from checks.base.sides import LANGUAGES, language_of
from checks.base.stale import Finding, stale_issues
from checks.base.values import Outcome, summarized
from checks.plan.suites import (
    NAME,
    STRINGS,
    SUITES,
    texts,
    unknown_keys,
    unknown_problem,
)
lazy from checks.base.exceptions import Exceptions

PART_KEYS = FrozenOrderedSet(("language", "path", "checks", "toolchains"))
PART_KEY_NAMES = ", ".join(f"`{key}`" for key in PART_KEYS)
PART_LANGUAGES = FrozenList(LANGUAGES)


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
    pure = PurePosixPath(path or "/")
    return (
        not pure.is_absolute()
        and ".." not in pure.parts
        and "\\" not in str(path)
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


def gate_command(part: Part, tier: str) -> FrozenList[str]:
    only = (f"--checks={','.join(part.checks)}",) if part.checks else ()
    return FrozenList((part.language, tier, *only, part.path))


def gate_outcome(parts: Sequence[Part], statuses: Sequence[int]) -> Outcome:
    failed = ", ".join(
        part.path
        for part, status in zip(parts, statuses, strict=True)
        if status
    )
    if not failed:
        return Outcome()
    return Outcome(FrozenList((f"checks gate-all: failed: {failed}",)), 1)


def matrix_entry(part: Part) -> dict[str, object]:
    return {
        "language": part.language,
        "path": part.path,
        "checks": ",".join(part.checks),
        "toolchains": list(part.toolchains),
    }


def gates(part: Part, language: str, path: str) -> bool:
    return (
        part.language == language
        and not part.checks
        and PurePosixPath(path).is_relative_to(part.path)
    )


def uncovered(
    paths: Sequence[str], parts: Sequence[Part]
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, language)
        for path in paths
        if (language := language_of(path))
        and not any(gates(part, language, path) for part in parts)
    )


def outside(path: str, language: str) -> str:
    return (
        f"{path}: no {language} part of {SUITES} gates it; fix: declare a"
        f' `[[part]]` with `language = "{language}"` and no `checks` whose'
        " `path` holds it, or move it into one"
    )


def covered(
    paths: Sequence[str], parts: Sequence[Part], exceptions: Exceptions
) -> Outcome:
    found = uncovered(paths, parts)
    issues = stale_issues(
        FrozenList(
            entry for entry in exceptions.entries if entry.rule == PARTS
        ),
        FrozenList(Finding(path, PARTS) for path in found),
    )
    return summarized(
        FrozenList(
            outside(path, language)
            for path, language in found.items()
            if not exceptions.covers(PARTS, path)
        )
        + FrozenList(f"{issue.path}: {issue.message}" for issue in issues)
    )
