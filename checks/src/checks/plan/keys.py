from dataclasses import dataclass, field
from functools import partial
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import UNUSED, load, mixed_unused, named
from checks.base import ast_grep
from checks.base.git_index import File, project, project_entries
from checks.base.values import Verdict, required
from checks.plan import units
from checks.plan.declaration import Command
from checks.plan.selection import SUITE
from checks.plan.suites import line
lazy from checks.base.exceptions import ExceptionDocument
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Malformed
lazy from checks.base.sides import Side
lazy from checks.plan.declaration import Context, Unit
lazy from checks.plan.suites import Suites

type Keyed = tuple[tuple[str, str], str]

GENERATED: Final = (
    "could not fingerprint generated inputs; fix: regenerate the inputs"
)


@final
@dataclass(frozen=True, slots=True)
class Facts:
    language: str
    standards: str
    toolchain: str
    generated: str
    packages: FrozenOrderedDict[str, str]
    exceptions: ExceptionDocument | Malformed | None
    code: units.Code = field(default_factory=units.Code)
    gate: FrozenList[str] = field(default_factory=FrozenList)
    claimed: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)
    config: FrozenList[File] = field(default_factory=FrozenList)


@final
@dataclass(frozen=True, slots=True)
class Listed:
    files: FrozenList[File]
    read: FrozenList[File]
    repository: FrozenList[File]
    shared: FrozenList[str]
    paired_unused: bool


@final
@dataclass(frozen=True, slots=True)
class Keys:
    keys: FrozenOrderedDict[tuple[str, str], str] = field(
        default_factory=FrozenOrderedDict
    )
    errors: FrozenList[str] = field(default_factory=FrozenList)


def filed(entries: Sequence[Entry]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}") for entry in entries
    )


def claimed(context: Context) -> FrozenOrderedSet[str]:
    found = ast_grep.rules(
        FrozenList(entry.path for entry in project_entries(context.snapshot))
    )
    return FrozenOrderedSet(
        path for rule, read in found.reads.items() for path in (rule, *read)
    )


def listed(facts: Facts, snapshot: Snapshot) -> Listed:
    files = filed(project(snapshot))
    entries = load(facts.exceptions).entries
    return Listed(
        files,
        FrozenList(file for file in files if file.path not in facts.claimed),
        filed(snapshot.worktree),
        FrozenList(entry.path for entry in named(entries)),
        mixed_unused(entries, FrozenList(file.path for file in files)),
    )


def tool_of(context: Context, unit: Unit) -> str | None:
    if unit.version is not None:
        return unit.version(context)
    return ",".join(required(context.pins, pin) for pin in unit.tools)


def side_of(unit: Unit, found: Listed) -> Side | None:
    return None if unit.check == UNUSED and found.paired_unused else unit.side


def inputs_of(context: Context, unit: Unit, found: Listed) -> str | None:
    if unit.inputs is not None:
        return unit.inputs(context)
    if unit.paths:
        return units.read_by_globs(found.files, unit.paths)
    return units.project_inputs(found.read, side_of(unit, found), found.shared)


def modules_of(found: object) -> Iterator[str]:
    if not isinstance(found, partial):
        yield found.__module__
        return
    yield from modules_of(found.func)
    given = FrozenList[object]((*found.args, *found.keywords.values()))
    for argument in given:
        if callable(argument):
            yield from modules_of(argument)


def code_modules(facts: Facts, unit: Unit) -> Iterator[str]:
    if isinstance(unit.run, Command):
        yield from facts.gate
    for found in callables(unit):
        yield from modules_of(found)


def callables(unit: Unit) -> Iterator[object]:
    if not isinstance(unit.run, Command | Verdict):
        yield unit.run
    yield from (
        found
        for found in (unit.version, unit.inputs, unit.reached)
        if found is not None
    )
    if unit.sources is None:
        return
    yield unit.sources.available
    yield unit.sources.proven
    yield unit.sources.inputs


def keying(
    facts: Facts, tools: Mapping[str, str], code: str, standards: str = ""
) -> units.Context:
    return units.Context(
        facts.language,
        standards or facts.standards,
        facts.toolchain,
        tools,
        facts.generated,
        code,
    )


def standards_of(facts: Facts, unit: Unit) -> str:
    if not unit.config:
        return facts.standards
    return units.digest((
        facts.standards,
        units.read_by_globs(facts.config, unit.config),
    ))


def tool_keying(facts: Facts, unit: Unit, tool: str) -> units.Context:
    return keying(
        facts,
        FrozenOrderedDict({unit.check: tool} if tool else {}),
        units.code_inputs(
            facts.code,
            FrozenList(code_modules(facts, unit)),
            facts.code.runner if unit.scope == "modules" else facts.code.always,
        ),
        standards_of(facts, unit),
    )


def source_keys(
    facts: Facts, context: Context, unit: Unit, tool: str
) -> FrozenList[Keyed]:
    if unit.sources is None:
        return FrozenList()
    inputs = unit.sources.inputs(context)
    if inputs is None:
        return FrozenList()
    scope = units.SOURCE_CANDIDATE
    return FrozenList((
        (
            (unit.check, scope),
            units.key(
                tool_keying(facts, unit, tool),
                unit.check,
                scope,
                units.digest((unit.sources.host, inputs)),
            ),
        ),
    ))


def package_keys(facts: Facts, unit: Unit, tool: str) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (unit.check, name),
            units.key(tool_keying(facts, unit, tool), unit.check, name, inputs),
        )
        for name, inputs in facts.packages.items()
        if not unit.packages or name in unit.packages
    )


def reached_of(context: Context, unit: Unit) -> Mapping[str, FrozenList[str]]:
    found = unit.reached(context) if unit.reached is not None else None
    return found if found is not None else FrozenOrderedDict()


def module_keys(
    facts: Facts, context: Context, unit: Unit, tool: str, found: Listed
) -> FrozenList[Keyed]:
    inputs = units.module_inputs(
        found.read, unit.packages, reached_of(context, unit)
    )
    return FrozenList(
        (
            (unit.check, name),
            units.key(
                tool_keying(facts, unit, tool),
                unit.check,
                name,
                required(inputs, name),
            ),
        )
        for name in unit.packages
    )


def file_keys(
    facts: Facts, context: Context, unit: Unit, tool: str, found: Listed
) -> FrozenList[Keyed]:
    reached = reached_of(context, unit)
    return FrozenList(
        (
            (unit.check, name),
            units.key(
                tool_keying(facts, unit, tool),
                unit.check,
                name,
                units.fingerprint(
                    FrozenList(
                        file
                        for file in found.files
                        if file.path == name
                        or file.path in reached.get(name, ())
                    )
                ),
            ),
        )
        for name in unit.packages
    )


def project_keys(
    facts: Facts, context: Context, unit: Unit, found: Listed, tool: str
) -> FrozenList[Keyed] | None:
    inputs = inputs_of(context, unit, found)
    if inputs is None:
        return None
    whole = units.key(
        tool_keying(facts, unit, tool), unit.check, units.PROJECT, inputs
    )
    return FrozenList((
        ((unit.check, units.PROJECT), whole),
        *source_keys(facts, context, unit, tool),
    ))


def keys_of(
    facts: Facts, context: Context, unit: Unit, found: Listed
) -> FrozenList[Keyed] | None:
    tool = tool_of(context, unit)
    if tool is None:
        return None
    match unit.scope:
        case "packages":
            return package_keys(facts, unit, tool)
        case "modules":
            return module_keys(facts, context, unit, tool, found)
        case "files":
            return file_keys(facts, context, unit, tool, found)
        case _:
            return project_keys(facts, context, unit, found, tool)


def suite_keys(
    facts: Facts, context: Context, suites: Suites, found: Listed
) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (SUITE, suite.name),
            units.key(
                keying(
                    facts,
                    FrozenOrderedDict(),
                    units.code_inputs(facts.code, (), facts.code.always),
                ),
                f"{SUITE} {line(suite)}",
                suite.name,
                units.digest((
                    units.suite_inputs(
                        suite,
                        found.files,
                        facts.packages,
                        FrozenList(
                            f"{tool}={required(context.pins, tool)}"
                            for tool in suite.tools
                        ),
                    ),
                    units.read_by_globs(found.repository, suite.reads),
                )),
            ),
        )
        for suite in suites.entries
    )


def unkeyed(unit: Unit) -> str:
    return (
        f"could not fingerprint what {unit.check} reads; fix: read what its"
        " gate printed, and run the gate again"
    )


def keys(
    facts: Facts, context: Context, declared: Sequence[Unit], suites: Suites
) -> Keys:
    if context.snapshot is None:
        return Keys()
    found = listed(facts, context.snapshot)
    taken = FrozenList(
        (unit, keys_of(facts, context, unit, found))
        for unit in declared
        if not isinstance(unit.run, Verdict)
    )
    if errors := FrozenList(
        unkeyed(unit) for unit, keyed in taken if keyed is None
    ):
        return Keys(errors=errors)
    return Keys(
        FrozenOrderedDict((
            *(pair for _, keyed in taken for pair in keyed or ()),
            *suite_keys(facts, context, suites, found),
        ))
    )
