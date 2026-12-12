from dataclasses import field
from functools import partial
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
from std.result import Err, Result
lazy from std.schema import Malformed

from checks.base import ast_grep
from checks.base.exceptions import UNUSED, load, mixed_unused, unused_by_name
from checks.base.git_index import File, project, project_entries
from checks.base.modules import module_name
from checks.base.sides import side_of
from checks.base.values import Verdict
from checks.plan import digests
from checks.plan.command_checks import line
from checks.plan.declaration import Command, UnreadableError, Whole
from checks.plan.selection import COMMAND_CHECK
lazy from checks.base.exceptions import ExceptionsFile
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.globs import Glob
lazy from checks.base.modules import ModuleName
lazy from checks.base.sides import Languages, Side
lazy from checks.plan.command_checks import CommandChecks
lazy from checks.plan.declaration import Check, Context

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
    exceptions: Result[ExceptionsFile, Malformed] | None
    code: digests.Code = field(default_factory=digests.Code)
    language_modules: FrozenList[ModuleName] = field(default_factory=FrozenList)
    claimed: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)
    config: FrozenList[File] = field(default_factory=FrozenList)


@final
@record
class Listed:
    files: FrozenList[File]
    read: FrozenList[File]
    repository: FrozenList[File]
    shared: FrozenList[Glob]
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


def listed(facts: Facts, *, snapshot: Snapshot, languages: Languages) -> Listed:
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
            entries,
            sided=FrozenList(
                (file.path, side)
                for file in files
                if (side := side_of(file.path, languages=languages))
            ),
        ),
    )


def tool_of(context: Context, *, check: Check) -> str | None:
    if check.version is not None:
        return check.version(context)
    return ",".join(context.pins.version(pin) for pin in check.tools)


def check_side(check: Check, *, found: Listed) -> Side | None:
    return None if check.name == UNUSED and found.paired_unused else check.side


def inputs_of(context: Context, *, check: Check, found: Listed) -> str | None:
    if check.inputs is not None:
        return check.inputs(context)
    if check.paths:
        return digests.read_by_globs(found.files, globs=check.paths)
    return digests.project_inputs(
        found.read,
        side=check_side(check, found=found),
        shared=found.shared,
        languages=context.languages,
    )


def modules_of(found: object) -> Iterator[ModuleName]:
    if not isinstance(found, partial):
        yield module_name(found.__module__)
        return
    yield from modules_of(found.func)
    given = FrozenList[object]((*found.args, *found.keywords.values()))
    for argument in given:
        if callable(argument):
            yield from modules_of(argument)


def code_modules(facts: Facts, *, check: Check) -> Iterator[ModuleName]:
    if isinstance(check.run, Command):
        yield from facts.language_modules
    for found in callables(check):
        yield from modules_of(found)


def callables(check: Check) -> Iterator[object]:
    if isinstance(check.run, Whole):
        yield check.run.run
    elif not isinstance(check.run, Command | Verdict):
        yield check.run
    yield from (
        found
        for found in (check.version, check.inputs, check.reached)
        if found is not None
    )
    if check.sources is None:
        return
    yield check.sources.available
    yield check.sources.proven
    yield check.sources.inputs


def keying(
    facts: Facts, *, tools: Mapping[str, str], code: str, standards: str = ""
) -> digests.Context:
    return digests.Context(
        language=facts.language,
        standards=standards or facts.standards,
        toolchain=facts.toolchain,
        tools=tools,
        input_key=facts.generated,
        code=code,
    )


def standards_of(facts: Facts, *, check: Check) -> str:
    if not check.config:
        return facts.standards
    return digests.digest((
        facts.standards,
        digests.read_by_globs(facts.config, globs=check.config),
    ))


def tool_keying(facts: Facts, *, check: Check, tool: str) -> digests.Context:
    return keying(
        facts,
        tools=FrozenOrderedDict(((check.name, tool),) if tool else ()),
        code=digests.code_inputs(
            facts.code,
            names=FrozenList(code_modules(facts, check=check)),
            always=facts.code.runner
            if check.scope == "modules"
            else facts.code.always,
        ),
        standards=standards_of(facts, check=check),
    )


def source_keys(
    facts: Facts, *, context: Context, check: Check, tool: str
) -> FrozenList[Keyed]:
    if check.sources is None:
        return FrozenList()
    inputs = check.sources.inputs(context)
    if inputs is None:
        return FrozenList()
    scope = digests.SOURCE_CANDIDATE
    return FrozenList((
        (
            (check.name, scope),
            digests.key(
                tool_keying(facts, check=check, tool=tool),
                check=check.name,
                scope=scope,
                inputs=digests.digest((check.sources.host, inputs)),
            ),
        ),
    ))


def package_keys(facts: Facts, *, check: Check, tool: str) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (check.name, name),
            digests.key(
                tool_keying(facts, check=check, tool=tool),
                check=check.name,
                scope=name,
                inputs=inputs,
            ),
        )
        for name, inputs in facts.packages.items()
        if not check.packages or name in check.packages
    )


def reached_of(
    context: Context, *, check: Check
) -> Mapping[str, FrozenList[str]]:
    found = check.reached(context) if check.reached is not None else None
    return found if found is not None else FrozenOrderedDict()


def module_keys(
    facts: Facts, *, context: Context, check: Check, tool: str, found: Listed
) -> FrozenList[Keyed]:
    inputs = digests.module_inputs(
        found.read,
        names=check.packages,
        reached=reached_of(context, check=check),
    )
    return FrozenList(
        (
            (check.name, name),
            digests.key(
                tool_keying(facts, check=check, tool=tool),
                check=check.name,
                scope=name,
                inputs=module,
            ),
        )
        for name, module in inputs.items()
    )


def file_keys(
    facts: Facts, *, context: Context, check: Check, tool: str, found: Listed
) -> FrozenList[Keyed]:
    reached = reached_of(context, check=check)
    return FrozenList(
        (
            (check.name, name),
            digests.key(
                tool_keying(facts, check=check, tool=tool),
                check=check.name,
                scope=name,
                inputs=digests.fingerprint(
                    FrozenList(
                        file
                        for file in found.files
                        if file.path == name
                        or file.path in reached.get(name, ())
                    )
                ),
            ),
        )
        for name in check.packages
    )


def project_keys(
    facts: Facts, *, context: Context, check: Check, found: Listed, tool: str
) -> FrozenList[Keyed] | None:
    inputs = inputs_of(context, check=check, found=found)
    if inputs is None:
        return None
    whole = digests.key(
        tool_keying(facts, check=check, tool=tool),
        check=check.name,
        scope=digests.PROJECT,
        inputs=inputs,
    )
    return FrozenList((
        ((check.name, digests.PROJECT), whole),
        *source_keys(facts, context=context, check=check, tool=tool),
    ))


def keys_of(
    facts: Facts, *, context: Context, check: Check, found: Listed
) -> FrozenList[Keyed] | None:
    tool = tool_of(context, check=check)
    if tool is None:
        return None
    match check.scope:
        case "packages":
            return package_keys(facts, check=check, tool=tool)
        case "modules":
            return module_keys(
                facts, context=context, check=check, tool=tool, found=found
            )
        case "files":
            return file_keys(
                facts, context=context, check=check, tool=tool, found=found
            )
        case _:
            return project_keys(
                facts, context=context, check=check, found=found, tool=tool
            )


def check_keys(
    facts: Facts, *, context: Context, check: Check, found: Listed
) -> FrozenList[Keyed] | None:
    try:
        return keys_of(facts, context=context, check=check, found=found)
    except UnreadableError:
        return FrozenList()


def command_check_keys(
    facts: Facts,
    *,
    context: Context,
    command_checks: CommandChecks,
    found: Listed,
) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (COMMAND_CHECK, check.name),
            digests.key(
                keying(
                    facts,
                    tools=FrozenOrderedDict(),
                    code=digests.code_inputs(
                        facts.code, names=(), always=facts.code.always
                    ),
                ),
                check=f"{COMMAND_CHECK} {line(check)}",
                scope=check.name,
                inputs=digests.digest((
                    digests.command_check_inputs(
                        check,
                        files=found.files,
                        packages=facts.packages,
                        tools=FrozenList(
                            f"{tool}={context.pins.version(tool)}"
                            for tool in check.tools
                        ),
                    ),
                    digests.read_by_globs(found.repository, globs=check.reads),
                )),
            ),
        )
        for check in command_checks.entries
    )


def unkeyed(check: Check) -> str:
    return (
        f"could not fingerprint what {check.name} reads; fix: read what its"
        " check printed, and run the check again"
    )


def keys(
    facts: Facts,
    *,
    context: Context,
    declared: Sequence[Check],
    command_checks: CommandChecks,
) -> Keys:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return Keys(errors=FrozenList((snapshot.error.message,)))
    found = listed(facts, snapshot=snapshot.value, languages=context.languages)
    taken = FrozenList(
        (check, check_keys(facts, context=context, check=check, found=found))
        for check in declared
        if not isinstance(check.run, Verdict)
    )
    if errors := FrozenList(
        unkeyed(check) for check, keyed in taken if keyed is None
    ):
        return Keys(errors=errors)
    return Keys(
        keys=FrozenOrderedDict((
            *(pair for _, keyed in taken for pair in keyed or ()),
            *command_check_keys(
                facts,
                context=context,
                command_checks=command_checks,
                found=found,
            ),
        ))
    )
