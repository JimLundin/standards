from dataclasses import field
from enum import StrEnum, auto
from itertools import groupby
from pathlib import PurePosixPath
from typing import Final, NewType, assert_never, final
lazy from collections.abc import Iterator, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record

from checks.base.guidance import Guided, Reach, Topic
from checks.base.stale import reported
from checks.base.values import Finding
lazy from checks.base.exceptions import RuleId
lazy from checks.base.sides import Language
lazy from checks.base.values import Outcome

SkillName = NewType("SkillName", str)

SKILLS: Final = PurePosixPath(".agents/skills")
PREFIX: Final = "standards-"
SKILL_FILE: Final = "SKILL.md"
EXAMPLES_FILE: Final = "examples.md"
REPOSITORY: Final = "repository"
CHECK: Final = "skills"
TITLES: Final = FrozenOrderedDict({
    "python": "Python",
    "rust": "Rust",
    "typescript": "TypeScript",
    REPOSITORY: "repository",
})
SUBJECTS: Final = FrozenOrderedDict({REPOSITORY: "the repository's files"})
ONLY_CORE: Final = "These rules apply only to core modules."
SETTINGS_SAY: Final = (
    " The project's settings say which modules are core and what a core may"
    " import:"
)
ORDER: Final = FrozenOrderedDict(
    (topic, place) for place, topic in enumerate(Topic)
)


@final
@record
class Snippet:
    code: str


class Linter(StrEnum):
    RUFF = auto()
    BASEDPYRIGHT = auto()
    VULTURE = auto()
    CLIPPY = auto()
    OXLINT = auto()
    KNIP = auto()


class Missing(StrEnum):
    NOTE = auto()
    TOPIC = auto()


@final
@record
class Unguided:
    missing: FrozenOrderedSet[Missing]


type Guide = Guided | Unguided


@final
@record
class RuleSource:
    rule: RuleId
    language: Language
    origin: str
    guide: Guide
    failing: Snippet | None = None
    passing: Snippet | None = None


@final
@record
class Guidance:
    rule: RuleId
    topic: Topic
    instruction: str
    failing: Snippet | None
    passing: Snippet | None


@final
@record
class Profile:
    tool: Linter
    summary: FrozenList[str]


@final
@record
class CoreSettings:
    part: PurePosixPath
    source: PurePosixPath
    modules: FrozenList[str]
    pure: FrozenList[str]


type Grouped = FrozenOrderedDict[Topic, FrozenList[Guidance]]


@final
@record
class Skill:
    name: SkillName
    language: Language
    guidance: Grouped
    profiles: FrozenList[Profile]
    core: Grouped = field(default_factory=FrozenOrderedDict)
    settings: FrozenList[CoreSettings] = field(default_factory=FrozenList)


def skill_name(language: Language) -> SkillName:
    return SkillName(f"{PREFIX}{language}")


def guidance_of(source: RuleSource, *, reach: Reach) -> Guidance | None:
    match source.guide:
        case Guided(note=note, topic=topic) if source.guide.reach == reach:
            return Guidance(
                rule=source.rule,
                topic=topic,
                instruction=note,
                failing=source.failing,
                passing=source.passing,
            )
        case Guided() | Unguided():
            return None
        case _:
            assert_never(source.guide)


def grouped(rules: Sequence[RuleSource], *, reach: Reach) -> Grouped:
    found = FrozenOrderedDict(
        (guidance.rule, guidance)
        for source in reversed(rules)
        if (guidance := guidance_of(source, reach=reach)) is not None
    )
    ordered = sorted(
        found.values(),
        key=lambda guidance: (ORDER[guidance.topic], guidance.rule),
    )
    return FrozenOrderedDict(
        (topic, FrozenList(members))
        for topic, members in groupby(ordered, key=lambda found: found.topic)
    )


def skills(
    rules: Sequence[RuleSource],
    *,
    profiles: Mapping[Language, Sequence[Profile]],
    settings: Mapping[Language, Sequence[CoreSettings]],
) -> FrozenList[Skill]:
    languages = FrozenOrderedSet((
        *(source.language for source in rules),
        *profiles,
    ))
    return FrozenList(
        skill_of(
            FrozenList(
                source for source in rules if source.language == language
            ),
            language=language,
            profiles=profiles.get(language, ()),
            settings=settings.get(language, ()),
        )
        for language in languages
    )


def skill_of(
    rules: Sequence[RuleSource],
    *,
    language: Language,
    profiles: Sequence[Profile],
    settings: Sequence[CoreSettings],
) -> Skill:
    return Skill(
        name=skill_name(language),
        language=language,
        guidance=grouped(rules, reach=Reach.EVERYWHERE),
        profiles=FrozenList(profiles),
        core=grouped(rules, reach=Reach.CORE),
        settings=FrozenList(settings),
    )


def unguided(rules: Sequence[RuleSource]) -> FrozenList[str]:
    return FrozenList(
        (
            f"{source.origin}: {source.rule} has no"
            f" {' or '.join(source.guide.missing)}; fix: give it"
            f" {' and '.join(f'a {each}' for each in source.guide.missing)}"
        )
        for source in rules
        if isinstance(source.guide, Unguided)
    )


def title(language: Language) -> str:
    return TITLES.get(language, language)


def subject(language: Language) -> str:
    return SUBJECTS.get(language, f"{title(language)} code")


def topic_lines(
    topic: Topic, *, members: Sequence[Guidance], level: str = "##"
) -> Iterator[str]:
    yield f"{level} {topic.name.replace('_', ' ').capitalize()}"
    yield ""
    yield from (f"- {each.instruction} (`{each.rule}`)" for each in members)
    yield ""


def code_names(names: Sequence[str]) -> str:
    match FrozenList(f"`{name}`" for name in names):
        case [*others, last] if others:
            return f"{', '.join(others)} and {last}"
        case quoted:
            return "".join(quoted)


def settings_line(settings: CoreSettings) -> str:
    declared = (
        f", and what `[tool.standards] pure` lists: {code_names(settings.pure)}."
        if settings.pure
        else "; `[tool.standards] pure` lists no other module."
    )
    return (
        f"- In `{settings.part}`, the layer contracts in `{settings.source}`"
        f" make {code_names(settings.modules)} core. A core module imports"
        f" only core modules and the pure standard library modules{declared}"
    )


def core_lines(skill: Skill) -> Iterator[str]:
    if not (skill.core or skill.settings):
        return
    yield "## In core modules"
    yield ""
    yield ONLY_CORE + (SETTINGS_SAY if skill.settings else "")
    yield ""
    if skill.settings:
        yield from map(settings_line, skill.settings)
        yield ""
    for topic, members in skill.core.items():
        yield from topic_lines(topic, members=members, level="###")


def profile_lines(profile: Profile) -> Iterator[str]:
    yield f"## The {profile.tool} profile"
    yield ""
    yield from (f"- {line}" for line in profile.summary)
    yield ""


def skill_text(skill: Skill) -> str:
    lines = (
        "---",
        f"name: {skill.name}",
        (
            f"description: The standards' rules for {subject(skill.language)}."
            f" Use whenever you write or edit {subject(skill.language)}."
        ),
        "---",
        "",
        f"# The {title(skill.language)} standards",
        "",
        (
            "`checks skills` writes this file from the rules the project"
            " enables; change a rule, then rerun it. Each rule's failing and"
            f" passing example is in [{EXAMPLES_FILE}]({EXAMPLES_FILE})."
        ),
        "",
        *(
            line
            for topic, members in skill.guidance.items()
            for line in topic_lines(topic, members=members)
        ),
        *core_lines(skill),
        *(
            line
            for profile in skill.profiles
            for line in profile_lines(profile)
        ),
    )
    return "\n".join(lines).rstrip("\n") + "\n"


def fenced(
    snippet: Snippet, *, language: Language, label: str
) -> Iterator[str]:
    yield f"{label}:"
    yield ""
    yield f"```{language}"
    yield snippet.code.rstrip("\n")
    yield "```"
    yield ""


def example_lines(guidance: Guidance, *, language: Language) -> Iterator[str]:
    if guidance.failing is None and guidance.passing is None:
        return
    yield f"## `{guidance.rule}`"
    yield ""
    if guidance.failing is not None:
        yield from fenced(guidance.failing, language=language, label="Fails")
    if guidance.passing is not None:
        yield from fenced(guidance.passing, language=language, label="Passes")


def every_guidance(skill: Skill) -> Iterator[Guidance]:
    for members in (*skill.guidance.values(), *skill.core.values()):
        yield from members


def examples_text(skill: Skill) -> str:
    found = FrozenList(
        line
        for guidance in every_guidance(skill)
        for line in example_lines(guidance, language=skill.language)
    )
    lines = (
        f"# Examples of the {title(skill.language)} standards",
        "",
        *(found or ("No rule here has an example.",)),
    )
    return "\n".join(lines).rstrip("\n") + "\n"


def folder_of(skill: Skill) -> PurePosixPath:
    return SKILLS / skill.name


def rendered(skill: Skill) -> FrozenOrderedDict[PurePosixPath, str]:
    folder = folder_of(skill)
    return FrozenOrderedDict({
        folder / SKILL_FILE: skill_text(skill),
        folder / EXAMPLES_FILE: examples_text(skill),
    })


def generated(path: PurePosixPath) -> bool:
    return (
        path.is_relative_to(SKILLS)
        and len(path.relative_to(SKILLS).parts) > 1
        and path.relative_to(SKILLS).parts[0].startswith(PREFIX)
    )


def drift_message(
    path: PurePosixPath,
    *,
    wanted: Mapping[PurePosixPath, str],
    committed: Mapping[PurePosixPath, str],
) -> str:
    match path in committed, path in wanted:
        case False, _:
            return "is missing; fix: run `checks skills` and commit it"
        case _, False:
            return "is no file `checks skills` writes; fix: run `checks skills`"
        case _:
            return "differs from what `checks skills` writes; fix: run `checks skills`"


def drifted(
    wanted: Mapping[PurePosixPath, str],
    *,
    committed: Mapping[PurePosixPath, str],
) -> Outcome:
    paths = FrozenOrderedSet((*wanted, *committed))
    return reported(
        FrozenList(
            Finding(
                rule=CHECK,
                message=drift_message(path, wanted=wanted, committed=committed),
                path=path,
            )
            for path in sorted(paths)
            if wanted.get(path) != committed.get(path)
        )
    )
