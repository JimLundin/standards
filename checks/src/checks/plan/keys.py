from dataclasses import field
from functools import partial
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Result

from checks.base import ast_grep
from checks.base.exceptions import UNUSED, load, mixed_unused, unused_by_name
from checks.base.git_index import File, project, project_entries
from checks.base.values import Verdict
from checks.plan import units
from checks.plan.declaration import Command, UnreadableError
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
@record
class Facts:
    language: str
    standards: str
    toolchain: str
    generated: str
    packages: FrozenOrderedDict[str, str]
    exceptions: Result[ExceptionDocument, Malformed] | None
    code: units.Code = field(default_factory=units.Code)
    gate: FrozenList[str] = field(default_factory=FrozenList)
    claimed: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)
    config: FrozenList[File] = field(default_factory=FrozenList)


@final
@record
class Listed:
    files: FrozenList[File]
    read: FrozenList[File]
    repository: FrozenList[File]
    shared: FrozenList[str]
    paired_unused: bool


@final
@record
class Keys:
    keys: FrozenOrderedDict[tuple[str, str], str] = field(
        default_factory=FrozenOrderedDict
    )
    errors: FrozenList[str] = field(default_factory=FrozenList)


def filed(entries: Sequence[Entry]) -> FrozenList[File]:
    return FrozenList(
        File(path=entry.path, blob=f"{entry.mode} {entry.blob}")
        for entry in entries
    )


def claimed(context: Context) -> FrozenOrderedSet[str]:
    found = ast_grep.rules(
        FrozenList(entry.path for entry in project_entries(context.snapshot))
    )
    return FrozenOrderedSet(
        path for rule, read in found.reads.items() for path in (rule, *read)
    )


def listed(facts: Facts, *, snapshot: Snapshot) -> Listed:
    files = filed(project(snapshot))
    entries = load(facts.exceptions).entries
    return Listed(
        files=files,
        read=FrozenList(
            file for file in files if file.path not in facts.claimed
        ),
        repository=filed(snapshot.worktree),
        shared=FrozenList(entry.path for entry in unused_by_name(entries)),
        paired_unused=mixed_unused(
            entries, paths=FrozenList(file.path for file in files)
        ),
    )


def tool_of(context: Context, *, unit: Unit) -> str | None:
    if unit.version is not None:
        return unit.version(context)
    return ",".join(context.pins.version(pin) for pin in unit.tools)


def side_of(unit: Unit, *, found: Listed) -> Side | None:
    return None if unit.check == UNUSED and found.paired_unused else unit.side


def inputs_of(context: Context, *, unit: Unit, found: Listed) -> str | None:
    if unit.inputs is not None:
        return unit.inputs(context)
    if unit.paths:
        return units.read_by_globs(found.files, globs=unit.paths)
    return units.project_inputs(
        found.read, side=side_of(unit, found=found), shared=found.shared
    )


def modules_of(found: object) -> Iterator[str]:
    if not isinstance(found, partial):
        yield found.__module__
        return
    yield from modules_of(found.func)
    given = FrozenList[object]((*found.args, *found.keywords.values()))
    for argument in given:
        if callable(argument):
            yield from modules_of(argument)


def code_modules(facts: Facts, *, unit: Unit) -> Iterator[str]:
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
    facts: Facts, *, tools: Mapping[str, str], code: str, standards: str = ""
) -> units.Context:
    return units.Context(
        language=facts.language,
        standards=standards or facts.standards,
        toolchain=facts.toolchain,
        tools=tools,
        input_key=facts.generated,
        code=code,
    )


def standards_of(facts: Facts, *, unit: Unit) -> str:
    if not unit.config:
        return facts.standards
    return units.digest((
        facts.standards,
        units.read_by_globs(facts.config, globs=unit.config),
    ))


def tool_keying(facts: Facts, *, unit: Unit, tool: str) -> units.Context:
    return keying(
        facts,
        tools=FrozenOrderedDict(((unit.check, tool),) if tool else ()),
        code=units.code_inputs(
            facts.code,
            names=FrozenList(code_modules(facts, unit=unit)),
            always=facts.code.runner
            if unit.scope == "modules"
            else facts.code.always,
        ),
        standards=standards_of(facts, unit=unit),
    )


def source_keys(
    facts: Facts, *, context: Context, unit: Unit, tool: str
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
                tool_keying(facts, unit=unit, tool=tool),
                check=unit.check,
                scope=scope,
                inputs=units.digest((unit.sources.host, inputs)),
            ),
        ),
    ))


def package_keys(facts: Facts, *, unit: Unit, tool: str) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (unit.check, name),
            units.key(
                tool_keying(facts, unit=unit, tool=tool),
                check=unit.check,
                scope=name,
                inputs=inputs,
            ),
        )
        for name, inputs in facts.packages.items()
        if not unit.packages or name in unit.packages
    )


def reached_of(
    context: Context, *, unit: Unit
) -> Mapping[str, FrozenList[str]]:
    found = unit.reached(context) if unit.reached is not None else None
    return found if found is not None else FrozenOrderedDict()


def module_keys(
    facts: Facts, *, context: Context, unit: Unit, tool: str, found: Listed
) -> FrozenList[Keyed]:
    inputs = units.module_inputs(
        found.read, names=unit.packages, reached=reached_of(context, unit=unit)
    )
    return FrozenList(
        (
            (unit.check, name),
            units.key(
                tool_keying(facts, unit=unit, tool=tool),
                check=unit.check,
                scope=name,
                inputs=module,
            ),
        )
        for name, module in inputs.items()
    )


def file_keys(
    facts: Facts, *, context: Context, unit: Unit, tool: str, found: Listed
) -> FrozenList[Keyed]:
    reached = reached_of(context, unit=unit)
    return FrozenList(
        (
            (unit.check, name),
            units.key(
                tool_keying(facts, unit=unit, tool=tool),
                check=unit.check,
                scope=name,
                inputs=units.fingerprint(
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
    facts: Facts, *, context: Context, unit: Unit, found: Listed, tool: str
) -> FrozenList[Keyed] | None:
    inputs = inputs_of(context, unit=unit, found=found)
    if inputs is None:
        return None
    whole = units.key(
        tool_keying(facts, unit=unit, tool=tool),
        check=unit.check,
        scope=units.PROJECT,
        inputs=inputs,
    )
    return FrozenList((
        ((unit.check, units.PROJECT), whole),
        *source_keys(facts, context=context, unit=unit, tool=tool),
    ))


def keys_of(
    facts: Facts, *, context: Context, unit: Unit, found: Listed
) -> FrozenList[Keyed] | None:
    tool = tool_of(context, unit=unit)
    if tool is None:
        return None
    match unit.scope:
        case "packages":
            return package_keys(facts, unit=unit, tool=tool)
        case "modules":
            return module_keys(
                facts, context=context, unit=unit, tool=tool, found=found
            )
        case "files":
            return file_keys(
                facts, context=context, unit=unit, tool=tool, found=found
            )
        case _:
            return project_keys(
                facts, context=context, unit=unit, found=found, tool=tool
            )


def unit_keys(
    facts: Facts, *, context: Context, unit: Unit, found: Listed
) -> FrozenList[Keyed] | None:
    try:
        return keys_of(facts, context=context, unit=unit, found=found)
    except UnreadableError:
        return FrozenList()


def suite_keys(
    facts: Facts, *, context: Context, suites: Suites, found: Listed
) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (SUITE, suite.name),
            units.key(
                keying(
                    facts,
                    tools=FrozenOrderedDict(),
                    code=units.code_inputs(
                        facts.code, names=(), always=facts.code.always
                    ),
                ),
                check=f"{SUITE} {line(suite)}",
                scope=suite.name,
                inputs=units.digest((
                    units.suite_inputs(
                        suite,
                        files=found.files,
                        packages=facts.packages,
                        tools=FrozenList(
                            f"{tool}={context.pins.version(tool)}"
                            for tool in suite.tools
                        ),
                    ),
                    units.read_by_globs(found.repository, globs=suite.reads),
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
    facts: Facts, *, context: Context, declared: Sequence[Unit], suites: Suites
) -> Keys:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return Keys(errors=FrozenList((snapshot.error.message,)))
    found = listed(facts, snapshot=snapshot.value)
    taken = FrozenList(
        (unit, unit_keys(facts, context=context, unit=unit, found=found))
        for unit in declared
        if not isinstance(unit.run, Verdict)
    )
    if errors := FrozenList(
        unkeyed(unit) for unit, keyed in taken if keyed is None
    ):
        return Keys(errors=errors)
    return Keys(
        keys=FrozenOrderedDict((
            *(pair for _, keyed in taken for pair in keyed or ()),
            *suite_keys(facts, context=context, suites=suites, found=found),
        ))
    )
