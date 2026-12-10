from dataclasses import field
from functools import partial
from itertools import chain
from re import Match
from re import compile as regex
from shlex import join
from typing import Final, TypedDict, final
lazy from collections.abc import Iterator, Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Result

from checks.base.pins import PinName, is_pin
from checks.base.schema import Malformed, Recoverable, TomlValue
lazy from checks.base.pins import Pins

SUITES: Final = "checks.toml"
SUITE_KEYS: Final = FrozenOrderedSet((
    "name",
    "command",
    "tools",
    "owns",
    "reads",
    "paths",
    "packages",
))
NAME: Final = regex(r"[a-z][a-z0-9-]*")
PIN: Final = regex(r"\$([A-Z][A-Z0-9_]*)")
SUITE: Final = "[[check]]"
TABLES: Final = FrozenOrderedSet(("check", "part", "docs", "generated"))
SUITE_KEY_NAMES: Final = ", ".join(f"`{key}`" for key in SUITE_KEYS)
STRINGS: Final = (
    "must be a list of strings; fix: write it as a list of non-empty strings"
)


@final
@record
class Suite:
    name: str
    command: FrozenList[str]
    tools: FrozenList[PinName] = field(default_factory=FrozenList)
    owns: FrozenList[str] = field(default_factory=FrozenList)
    reads: FrozenList[str] = field(default_factory=FrozenList)
    paths: FrozenList[str] = field(default_factory=FrozenList)
    packages: FrozenList[str] = field(default_factory=FrozenList)


@final
@record
class Suites:
    entries: FrozenList[Suite]
    problems: FrozenList[str]


def unknown_keys(
    fields: Mapping[str, object], *, known: OrderedSet[str]
) -> str:
    return ", ".join(sorted(key for key in fields if key not in known))


def unknown_problem(where: str, *, unknown: str, known: str) -> str:
    return f"{where} has unknown keys: {unknown}; fix: remove them, keeping {known}"


def texts(value: Sequence[str] | None) -> FrozenList[str] | None:
    return FrozenList(value) if value is not None and all(value) else None


def package_problems(
    where: str,
    *,
    fields: SuiteFields,
    language: str,
    packages: Sequence[str] | None,
) -> Iterator[str]:
    named = texts(fields.get("packages")) or FrozenList()
    if not named:
        return
    if packages is None:
        yield (
            f"{where} packages name workspace packages, which a {language}"
            " project has none of; fix: name the files in `paths` instead"
        )
        return
    yield from (
        (
            f"{where} names no workspace package `{name}`; fix: name a"
            f" package of the workspace, or remove `{name}`"
        )
        for name in named
        if name not in packages
    )


def tool_problems(where: str, *, value: Sequence[str] | None) -> Iterator[str]:
    tools = texts(value)
    if tools is None:
        yield f'{where} tools {STRINGS}, such as `tools = ["NODE"]`'
        return
    yield from (
        (
            f"{where} names no pinned tool `{tool}`; fix: pin `{tool}` in"
            f" tools.env, or remove it from `tools`"
        )
        for tool in tools
        if not is_pin(tool)
    )


def command_problems(
    where: str, *, command: Sequence[str] | None
) -> Iterator[str]:
    words = texts(command)
    if not words:
        yield (
            f"{where} has no command; fix: set `command` to the list of"
            " arguments that runs the check, such as"
            ' `command = ["tools/scrub", "--check"]`'
        )
        return
    if any("\n" in word or "\t" in word for word in words):
        yield (
            f"{where} command holds a line break or a tab; fix: write each"
            " argument on one line without tabs, or move it into a script"
        )


def suite_problems(
    where: str,
    *,
    fields: SuiteFields,
    language: str,
    packages: Sequence[str] | None,
) -> Iterator[str]:
    if unknown := unknown_keys(fields, known=SUITE_KEYS):
        yield unknown_problem(where, unknown=unknown, known=SUITE_KEY_NAMES)
        return
    name, command = fields.get("name"), fields.get("command")
    if name is None or not NAME.fullmatch(name):
        yield (
            f"{where} has no name of lowercase letters, digits and -; fix: set"
            ' `name`, such as `name = "ip-scrub"`'
        )
    yield from command_problems(where, command=command)
    yield from tool_problems(where, value=fields.get("tools", ()))
    for key, value, example in (
        ("owns", fields.get("owns", ()), "web/**"),
        ("reads", fields.get("reads", ()), "shared/**"),
        ("paths", fields.get("paths", ()), "src/**"),
        ("packages", fields.get("packages", ()), "core"),
    ):
        if texts(value) is None:
            yield f'{where} {key} {STRINGS}, such as `{key} = ["{example}"]`'
    yield from package_problems(
        where, fields=fields, language=language, packages=packages
    )


def parse_suite(fields: SuiteFields) -> Suite:
    return Suite(
        name=str(fields.get("name")),
        command=texts(fields.get("command")) or FrozenList(),
        tools=FrozenList(
            tool for tool in texts(fields.get("tools")) or () if is_pin(tool)
        ),
        owns=texts(fields.get("owns")) or FrozenList(),
        reads=texts(fields.get("reads")) or FrozenList(),
        paths=texts(fields.get("paths")) or FrozenList(),
        packages=texts(fields.get("packages")) or FrozenList(),
    )


class SuiteFields(TypedDict, total=False, extra_items=TomlValue):
    name: Recoverable[str]
    command: Recoverable[Sequence[str]]
    tools: Recoverable[Sequence[str]]
    owns: Recoverable[Sequence[str]]
    reads: Recoverable[Sequence[str]]
    paths: Recoverable[Sequence[str]]
    packages: Recoverable[Sequence[str]]


class SuiteDocument(TypedDict, total=False, extra_items=TomlValue):
    check: Sequence[Recoverable[SuiteFields]]
    generated: Recoverable[str]


def repeats(
    where: str, *, fields: SuiteFields, earlier: Sequence[str]
) -> FrozenList[str]:
    repeat = (
        f"{where} repeats the name `{fields.get('name')}`; fix:"
        " give each check its own name"
    )
    return FrozenList((repeat,) if fields.get("name") in earlier else ())


def load(
    document: Result[SuiteDocument, Malformed] | None,
    *,
    language: str,
    packages: Sequence[str] | None,
) -> Suites:
    if isinstance(document, Err):
        problem = (
            f"{SUITES}: {document.error.message}; fix: correct the TOML there"
        )
        return Suites(entries=FrozenList(), problems=FrozenList((problem,)))
    data = document.value if document is not None else SuiteDocument()
    problems = FrozenList(
        f"{SUITES}: unknown table `{key}`; fix: remove it, or make it a {SUITE}"
        for key in data
        if key not in TABLES
    )
    entries = FrozenList(
        entry or SuiteFields() for entry in data.get("check", ())
    )
    names = FrozenList(str(fields.get("name")) for fields in entries)
    checked = FrozenList(
        (
            fields,
            FrozenList((
                *suite_problems(
                    where := f"{SUITES}: check {index + 1}",
                    fields=fields,
                    language=language,
                    packages=packages,
                ),
                *repeats(where, fields=fields, earlier=names[:index]),
            )),
        )
        for index, fields in enumerate(entries)
    )
    return Suites(
        entries=FrozenList(
            parse_suite(fields) for fields, found in checked if not found
        ),
        problems=FrozenList((
            *problems,
            *chain.from_iterable(found for _, found in checked),
        )),
    )


def line(suite: Suite) -> str:
    return join(suite.command)


def pin(found: Match[str], *, suite: Suite, pins: Pins) -> str:
    name = found.group(1)
    if is_pin(name) and name in suite.tools:
        return pins.version(name)
    return found.group()


def argv(suite: Suite, *, pins: Pins) -> FrozenList[str]:
    return FrozenList(
        PIN.sub(partial(pin, suite=suite, pins=pins), word)
        for word in suite.command
    )


def owned_by_suites(loaded: Suites) -> FrozenList[str]:
    if loaded.problems:
        return FrozenList()
    return FrozenList(glob for suite in loaded.entries for glob in suite.owns)


def nameable(packages: Sequence[str], *, named: bool) -> FrozenList[str] | None:
    return FrozenList(packages) if named else None
