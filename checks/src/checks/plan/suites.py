import re
import shlex
from dataclasses import dataclass, field
from functools import partial
from typing import TypedDict
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import Malformed, Recoverable, TomlValue
from checks.base.values import required
from checks.plan.results import TIERS

SUITES = "checks.toml"
SUITE_KEYS = FrozenOrderedSet((
    "name",
    "command",
    "tools",
    "owns",
    "reads",
    "when",
))
WHEN_KEYS = FrozenOrderedSet(("tier", "paths", "packages"))
NAME = re.compile(r"[a-z][a-z0-9-]*")
PIN = re.compile(r"\$([A-Z][A-Z0-9_]*)")
TIER_NAMES = " or ".join(f"`{tier}`" for tier in TIERS)
SUITE = "[[suite]]"
TABLES = FrozenOrderedSet(("suite", "part", "docs"))
SUITE_KEY_NAMES = ", ".join(f"`{key}`" for key in SUITE_KEYS)
WHEN_KEY_NAMES = ", ".join(f"`{key}`" for key in WHEN_KEYS)
STRINGS = (
    "must be a list of strings; fix: write it as a list of non-empty strings"
)


@dataclass(frozen=True, slots=True)
class Trigger:
    tier: str
    paths: FrozenList[str] = field(default_factory=FrozenList)
    packages: FrozenList[str] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Suite:
    name: str
    command: FrozenList[str]
    triggers: FrozenList[Trigger]
    tools: FrozenList[str] = field(default_factory=FrozenList)
    owns: FrozenList[str] = field(default_factory=FrozenList)
    reads: FrozenList[str] = field(default_factory=FrozenList)


@dataclass(frozen=True, slots=True)
class Suites:
    entries: FrozenList[Suite]
    problems: FrozenList[str]


def unknown_keys(
    fields: Mapping[str, object], known: FrozenOrderedSet[str]
) -> str:
    return ", ".join(sorted(key for key in fields if key not in known))


def unknown_problem(where: str, unknown: str, known: str) -> str:
    return f"{where} has unknown keys: {unknown}; fix: remove them, keeping {known}"


def texts(value: Sequence[str] | None) -> FrozenList[str] | None:
    return FrozenList(value) if value is not None and all(value) else None


def trigger_problems(
    where: str,
    fields: TriggerFields,
    language: str,
    packages: Sequence[str] | None,
) -> Iterator[str]:
    unknown = unknown_keys(fields, WHEN_KEYS)
    if unknown:
        yield unknown_problem(where, unknown, WHEN_KEY_NAMES)
        return
    if fields.get("tier") not in TIERS:
        yield f"{where} has no valid tier; fix: set `tier` to {TIER_NAMES}"
    for key, value in (
        ("paths", fields.get("paths", ())),
        ("packages", fields.get("packages", ())),
    ):
        if texts(value) is None:
            yield f'{where} {key} {STRINGS}, such as `{key} = ["x"]`'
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


def parse_trigger(fields: TriggerFields) -> Trigger:
    return Trigger(
        str(fields.get("tier")),
        texts(fields.get("paths")) or FrozenList(),
        texts(fields.get("packages")) or FrozenList(),
    )


def tool_problems(
    where: str, value: Sequence[str] | None, pinned: Sequence[str]
) -> Iterator[str]:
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
        if tool not in pinned
    )


def command_problems(
    where: str, command: Sequence[str] | None
) -> Iterator[str]:
    words = texts(command)
    if not words:
        yield (
            f"{where} has no command; fix: set `command` to the list of"
            " arguments that runs the suite, such as"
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
    fields: SuiteFields,
    language: str,
    packages: Sequence[str] | None,
    pinned: Sequence[str],
) -> Iterator[str]:
    unknown = unknown_keys(fields, SUITE_KEYS)
    if unknown:
        yield unknown_problem(where, unknown, SUITE_KEY_NAMES)
        return
    name, command = fields.get("name"), fields.get("command")
    if name is None or not NAME.fullmatch(name):
        yield (
            f"{where} has no name of lowercase letters, digits and -; fix: set"
            ' `name`, such as `name = "ip-scrub"`'
        )
    yield from command_problems(where, command)
    yield from tool_problems(where, fields.get("tools", ()), pinned)
    if texts(fields.get("owns", ())) is None:
        yield f'{where} owns {STRINGS}, such as `owns = ["web/**"]`'
    if texts(fields.get("reads", ())) is None:
        yield f'{where} reads {STRINGS}, such as `reads = ["shared/**"]`'
    whens = fields.get("when") or ()
    if not whens:
        yield (
            f"{where} has no [[suite.when]]; fix: add a [[suite.when]] with"
            f" a `tier` of {TIER_NAMES}"
        )
    for index, when in enumerate(whens, start=1):
        yield from trigger_problems(
            f"{where} when {index}", when or TriggerFields(), language, packages
        )


def parse_suite(fields: SuiteFields) -> Suite:
    return Suite(
        str(fields.get("name")),
        texts(fields.get("command")) or FrozenList(),
        FrozenList(
            parse_trigger(when)
            for when in fields.get("when") or ()
            if when is not None
        ),
        texts(fields.get("tools")) or FrozenList(),
        texts(fields.get("owns")) or FrozenList(),
        texts(fields.get("reads")) or FrozenList(),
    )


class TriggerFields(TypedDict, total=False, extra_items=TomlValue):
    tier: Recoverable[str]
    paths: Recoverable[Sequence[str]]
    packages: Recoverable[Sequence[str]]


class SuiteFields(TypedDict, total=False, extra_items=TomlValue):
    name: Recoverable[str]
    command: Recoverable[Sequence[str]]
    when: Recoverable[Sequence[Recoverable[TriggerFields]]]
    tools: Recoverable[Sequence[str]]
    owns: Recoverable[Sequence[str]]
    reads: Recoverable[Sequence[str]]


class SuiteDocument(TypedDict, total=False, extra_items=TomlValue):
    suite: Sequence[Recoverable[SuiteFields]]


def load(
    document: SuiteDocument | Malformed | None,
    language: str,
    packages: Sequence[str] | None,
    pinned: Sequence[str] = (),
) -> Suites:
    if isinstance(document, Malformed):
        problem = f"{SUITES}: {document.message}; fix: correct the TOML there"
        return Suites(FrozenList(), FrozenList((problem,)))
    data = document if document is not None else SuiteDocument()
    problems = FrozenList(
        f"{SUITES}: unknown table `{key}`; fix: remove it, or make it a {SUITE}"
        for key in data
        if key not in TABLES
    )
    names: FrozenList[str] = FrozenList()
    suites: FrozenList[Suite] = FrozenList()
    for index, entry in enumerate(data.get("suite", ())):
        fields = entry or SuiteFields()
        where = f"{SUITES}: suite {index + 1}"
        found = FrozenList(
            suite_problems(where, fields, language, packages, pinned)
        )
        if fields.get("name") in names:
            found += (
                (
                    f"{where} repeats the name `{fields.get('name')}`; fix:"
                    " give each suite its own name"
                ),
            )
        names += (str(fields.get("name")),)
        problems += found
        if not found:
            suites += (parse_suite(fields),)
    return Suites(suites, problems)


def at(tier: str, trigger: Trigger) -> bool:
    return TIERS.index(trigger.tier) <= TIERS.index(tier)


def active(suite: Suite, tier: str) -> FrozenList[Trigger]:
    return FrozenList(
        trigger for trigger in suite.triggers if at(tier, trigger)
    )


def line(suite: Suite) -> str:
    return shlex.join(suite.command)


def pin(suite: Suite, pins: Mapping[str, str], found: re.Match[str]) -> str:
    name = found.group(1)
    return required(pins, name) if name in suite.tools else found.group()


def argv(suite: Suite, pins: Mapping[str, str]) -> FrozenList[str]:
    return FrozenList(
        PIN.sub(partial(pin, suite, pins), word) for word in suite.command
    )


def owned_by_suites(loaded: Suites) -> FrozenList[str]:
    if loaded.problems:
        return FrozenList()
    return FrozenList(glob for suite in loaded.entries for glob in suite.owns)


def nameable(packages: Sequence[str], *, named: bool) -> FrozenList[str] | None:
    return FrozenList(packages) if named else None
