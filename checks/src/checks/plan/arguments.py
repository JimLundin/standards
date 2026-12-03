from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.base.decoding import closed_record
from checks.plan.budget import CEILING_VARIABLE, ceiling_of
from checks.plan.results import at_least
from checks.plan.selection import Selection
lazy from checks.base.sides import Language
lazy from checks.plan.results import Tier
lazy from checks.plan.selection import Mode


@closed_record
@dataclass(frozen=True, slots=True)
class Flags:
    language: Language
    words: Sequence[str]
    no_cache: bool
    verify: bool
    verify_plan: bool
    affected: bool
    plan: bool
    checks: str | None
    suite: str | None
    suites: str | None
    duplication_base: str | None


@dataclass(frozen=True, slots=True)
class Arguments:
    language: Language
    tier: Tier
    project: str
    mode: Mode
    lookup: bool
    checks: FrozenList[str] | None
    suite: str | None
    suites: FrozenList[str] | None
    duplication_base: str | None


def tier_of(word: str) -> Tier | None:
    match word:
        case "commit" | "step" | "release":
            return word
        case _:
            return None


def tiers_in(words: Sequence[str]) -> FrozenList[Tier]:
    return FrozenList(
        tier for word in words if (tier := tier_of(word)) is not None
    )


def projects_in(words: Sequence[str]) -> FrozenList[str]:
    return FrozenList(word for word in words if tier_of(word) is None)


def rejection(flags: Flags) -> str | None:
    tiers = tiers_in(flags.words)
    projects = projects_in(flags.words)
    verifying = flags.verify or flags.verify_plan
    problems = (
        (len(tiers) > 1, f"more than one tier: {' '.join(tiers)}"),
        (len(projects) > 1, f"more than one project: {' '.join(projects)}"),
        (
            flags.duplication_base is not None and not flags.duplication_base,
            "--duplication-base needs a git revision",
        ),
        (
            verifying and flags.no_cache,
            "--verify reads the recorded passes, which --no-cache ignores",
        ),
        (
            verifying and flags.affected,
            "--verify and --affected are two dry runs; pick one",
        ),
        (
            flags.plan and (verifying or flags.affected),
            "--plan is a dry run of its own; drop --verify or --affected",
        ),
    )
    return next((message for found, message in problems if found), None)


def mode_of(flags: Flags) -> Mode:
    if flags.verify_plan:
        return "verify-plan"
    if flags.verify:
        return "verify"
    if flags.plan:
        return "plan"
    return "affected" if flags.affected else "run"


def names(value: str | None) -> FrozenList[str] | None:
    return (
        FrozenList(name for name in value.split(",") if name)
        if value is not None
        else None
    )


def first[T](items: Sequence[T], default: T) -> T:
    return next(iter(items), default)


def arguments_of(flags: Flags) -> Arguments:
    return Arguments(
        language=flags.language,
        tier=first(tiers_in(flags.words), "commit"),
        project=first(projects_in(flags.words), "."),
        mode=mode_of(flags),
        lookup=not flags.no_cache,
        checks=names(flags.checks),
        suite=flags.suite or None,
        suites=names(flags.suites),
        duplication_base=flags.duplication_base,
    )


def in_ci(environment: Mapping[str, str]) -> bool:
    return environment.get("CI", "") not in {"", "false"}


def strict(tier: Tier, environment: Mapping[str, str]) -> bool:
    return in_ci(environment) or at_least(tier, "step")


def refusal(arguments: Arguments, environment: Mapping[str, str]) -> str | None:
    allowed = (
        arguments.tier == "commit"
        or arguments.mode != "run"
        or in_ci(environment)
        or environment.get("STANDARDS_LOCAL_TIERS") == "1"
    )
    if allowed:
        return None
    return (
        f"{arguments.tier} runs only in CI; fix: set STANDARDS_LOCAL_TIERS=1"
        " on a machine the owner allows"
    )


def refused(
    arguments: Arguments, environment: Mapping[str, str], *, folder: bool
) -> str | None:
    missing = None if folder else f"{arguments.project} is no project folder"
    budget = ceiling_of(environment.get(CEILING_VARIABLE)).error
    return refusal(arguments, environment) or missing or budget


def selection_of(
    arguments: Arguments, environment: Mapping[str, str]
) -> Selection:
    return Selection(
        tier=arguments.tier,
        mode=arguments.mode,
        lookup=arguments.lookup,
        checks=arguments.checks,
        suites=arguments.suites,
        suite=arguments.suite,
        strict=strict(arguments.tier, environment),
    )
