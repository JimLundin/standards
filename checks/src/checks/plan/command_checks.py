import re
from dataclasses import field
from functools import partial
from itertools import chain
from re import Match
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

CHECKS_TOML: Final = "checks.toml"
COMMAND_CHECK_KEYS: Final = FrozenOrderedSet((
    "name",
    "command",
    "tools",
    "owns",
    "reads",
    "paths",
    "packages",
))
NAME: Final = re.compile(r"[a-z][a-z0-9-]*")
PIN: Final = re.compile(r"\$([A-Z][A-Z0-9_]*)")
CHECK_TABLE: Final = "[[check]]"
TABLES: Final = FrozenOrderedSet(("check", "part", "docs", "generated", "e2e"))
PART_E2E: Final = (
    f"{CHECKS_TOML}: a part's own {CHECKS_TOML} declares `[[e2e]]`, which"
    " the gate reads only from the root; fix: move the table to the root"
    f" {CHECKS_TOML}, beside the `[[part]]` tables, with `path` from the root"
)
COMMAND_CHECK_KEY_NAMES: Final = ", ".join(
    f"`{key}`" for key in COMMAND_CHECK_KEYS
)
STRINGS: Final = (
    "must be a list of strings; fix: write it as a list of non-empty strings"
)


@final
@record
class CommandCheck:
    name: str
    command: FrozenList[str]
    tools: FrozenList[PinName] = field(default_factory=FrozenList)
    owns: FrozenList[str] = field(default_factory=FrozenList)
    reads: FrozenList[str] = field(default_factory=FrozenList)
    paths: FrozenList[str] = field(default_factory=FrozenList)
    packages: FrozenList[str] = field(default_factory=FrozenList)


@final
@record
class CommandChecks:
    entries: FrozenList[CommandCheck]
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
    fields: CommandCheckFields,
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


def command_check_problems(
    where: str,
    *,
    fields: CommandCheckFields,
    language: str,
    packages: Sequence[str] | None,
) -> Iterator[str]:
    if unknown := unknown_keys(fields, known=COMMAND_CHECK_KEYS):
        yield unknown_problem(
            where, unknown=unknown, known=COMMAND_CHECK_KEY_NAMES
        )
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


def parse_command_check(fields: CommandCheckFields) -> CommandCheck:
    return CommandCheck(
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


class CommandCheckFields(TypedDict, total=False, extra_items=TomlValue):
    name: Recoverable[str]
    command: Recoverable[Sequence[str]]
    tools: Recoverable[Sequence[str]]
    owns: Recoverable[Sequence[str]]
    reads: Recoverable[Sequence[str]]
    paths: Recoverable[Sequence[str]]
    packages: Recoverable[Sequence[str]]


class EndToEndFields(TypedDict, total=False, extra_items=TomlValue):
    path: Recoverable[str]


class ChecksDocument(TypedDict, total=False, extra_items=TomlValue):
    check: Sequence[Recoverable[CommandCheckFields]]
    e2e: Sequence[Recoverable[EndToEndFields]]
    generated: Recoverable[str]


def repeats(
    where: str, *, fields: CommandCheckFields, earlier: Sequence[str]
) -> FrozenList[str]:
    repeat = (
        f"{where} repeats the name `{fields.get('name')}`; fix:"
        " give each check its own name"
    )
    return FrozenList((repeat,) if fields.get("name") in earlier else ())


def load(
    document: Result[ChecksDocument, Malformed] | None,
    *,
    language: str,
    packages: Sequence[str] | None,
) -> CommandChecks:
    if isinstance(document, Err):
        problem = f"{CHECKS_TOML}: {document.error.message}; fix: correct the TOML there"
        return CommandChecks(
            entries=FrozenList(), problems=FrozenList((problem,))
        )
    data = document.value if document is not None else ChecksDocument()
    problems = FrozenList(
        f"{CHECKS_TOML}: unknown table `{key}`; fix: remove it, or make it a {CHECK_TABLE}"
        for key in data
        if key not in TABLES
    ) + FrozenList((PART_E2E,) if "e2e" in data and "part" not in data else ())
    entries = FrozenList(
        entry or CommandCheckFields() for entry in data.get("check", ())
    )
    names = FrozenList(str(fields.get("name")) for fields in entries)
    checked = FrozenList(
        (
            fields,
            FrozenList((
                *command_check_problems(
                    where := f"{CHECKS_TOML}: check {index + 1}",
                    fields=fields,
                    language=language,
                    packages=packages,
                ),
                *repeats(where, fields=fields, earlier=names[:index]),
            )),
        )
        for index, fields in enumerate(entries)
    )
    return CommandChecks(
        entries=FrozenList(
            parse_command_check(fields)
            for fields, found in checked
            if not found
        ),
        problems=FrozenList((
            *problems,
            *chain.from_iterable(found for _, found in checked),
        )),
    )


def line(check: CommandCheck) -> str:
    return join(check.command)


def pin(found: Match[str], *, check: CommandCheck, pins: Pins) -> str:
    name = found.group(1)
    if is_pin(name) and name in check.tools:
        return pins.version(name)
    return found.group()


def argv(check: CommandCheck, *, pins: Pins) -> FrozenList[str]:
    return FrozenList(
        PIN.sub(partial(pin, check=check, pins=pins), word)
        for word in check.command
    )


def owned_by_command_checks(loaded: CommandChecks) -> FrozenList[str]:
    if loaded.problems:
        return FrozenList()
    return FrozenList(glob for check in loaded.entries for glob in check.owns)


def nameable(packages: Sequence[str], *, named: bool) -> FrozenList[str] | None:
    return FrozenList(packages) if named else None
