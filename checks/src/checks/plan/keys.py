from dataclasses import dataclass, field
lazy from collections.abc import Iterator, Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.base.exceptions import UNUSED, load, mixed_unused, named
from checks.base.git_index import File, project
from checks.base.values import required
from checks.plan import units
from checks.plan.declaration import Verdict
from checks.plan.selection import SUITE
from checks.plan.suites import active, line
lazy from checks.base.git_index import Snapshot
lazy from checks.base.shell_data import UnitRecord
lazy from checks.base.sides import Language, Side
lazy from checks.plan.declaration import Context, Unit
lazy from checks.plan.results import Tier
lazy from checks.plan.suites import Suites

type Keyed = tuple[tuple[str, str], str]

GENERATED = "could not fingerprint generated inputs; fix: regenerate the inputs"


@dataclass(frozen=True, slots=True)
class Facts:
    language: Language
    tier: Tier
    standards: str
    toolchain: str
    generated: str
    packages: FrozenOrderedDict[str, str]
    exceptions: str | None
    config: str


@dataclass(frozen=True, slots=True)
class Listed:
    files: FrozenList[File]
    shared: FrozenList[str]
    paired_unused: bool


@dataclass(frozen=True, slots=True)
class Keys:
    keys: FrozenOrderedDict[tuple[str, str], str] = field(
        default_factory=FrozenOrderedDict
    )
    errors: FrozenList[str] = field(default_factory=FrozenList)


def listed(facts: Facts, snapshot: Snapshot) -> Listed:
    files = FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}")
        for entry in project(snapshot)
    )
    entries = load(facts.exceptions).entries
    return Listed(
        files,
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
    return units.project_inputs(found.files, side_of(unit, found), found.shared)


def keying(facts: Facts, check: str = "", tool: str = "") -> units.Context:
    return units.Context(
        facts.language,
        facts.standards,
        facts.toolchain,
        FrozenOrderedDict({check: tool} if tool else {}),
        facts.generated,
    )


def unit_keys(records: Sequence[UnitRecord]) -> Iterator[Keyed]:
    for record in records:
        match record:
            case ("unit", check, scope, key):
                yield (check, scope), key
            case _:
                pass


def source_keys(
    facts: Facts, unit: Unit, tool: str, found: Listed
) -> Iterator[Keyed]:
    if unit.sources is None:
        return
    arguments = (
        f"--project={unit.check}",
        f"--source-candidate={unit.check}",
        f"--source-host={unit.sources.host}",
    )
    yield from unit_keys(
        units.source_candidates(
            arguments,
            keying(facts, unit.check, tool),
            found.files,
            facts.config,
        )
    )


def package_keys(facts: Facts, unit: Unit, tool: str) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (unit.check, name),
            units.key(
                keying(facts, unit.check, tool), unit.check, name, inputs
            ),
        )
        for name, inputs in facts.packages.items()
        if not unit.packages or name in unit.packages
    )


def keys_of(
    facts: Facts, context: Context, unit: Unit, found: Listed
) -> FrozenList[Keyed] | None:
    tool = tool_of(context, unit)
    if tool is None:
        return None
    if unit.scope == "packages":
        return package_keys(facts, unit, tool)
    inputs = inputs_of(context, unit, found)
    if inputs is None:
        return None
    whole = units.key(
        keying(facts, unit.check, tool), unit.check, units.PROJECT, inputs
    )
    return FrozenList((
        ((unit.check, units.PROJECT), whole),
        *source_keys(facts, unit, tool, found),
    ))


def suite_keys(
    facts: Facts, context: Context, suites: Suites, files: Sequence[File]
) -> FrozenList[Keyed]:
    return FrozenList(
        (
            (SUITE, suite.name),
            units.key(
                keying(facts),
                f"{SUITE} {line(suite)}",
                suite.name,
                units.suite_inputs(
                    triggers,
                    suite.owns,
                    files,
                    facts.packages,
                    FrozenList(
                        f"{tool}={required(context.pins, tool)}"
                        for tool in suite.tools
                    ),
                ),
            ),
        )
        for suite in suites.entries
        if (triggers := active(suite, facts.tier))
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
    errors = FrozenList(unkeyed(unit) for unit, keyed in taken if keyed is None)
    if errors:
        return Keys(errors=errors)
    return Keys(
        FrozenOrderedDict((
            *(pair for _, keyed in taken for pair in keyed or ()),
            *suite_keys(facts, context, suites, found.files),
        ))
    )
