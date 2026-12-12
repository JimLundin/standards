from enum import StrEnum, auto
from itertools import groupby
from pathlib import PurePosixPath
from typing import Final, NewType, assert_never, final
lazy from collections.abc import Iterator, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record

from checks.base.guidance import Guided, Topic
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
class Skill:
    name: SkillName
    language: Language
    guidance: FrozenOrderedDict[Topic, FrozenList[Guidance]]
    profiles: FrozenList[Profile]


def skill_name(language: Language) -> SkillName:
    return SkillName(f"{PREFIX}{language}")


def guidance_of(source: RuleSource) -> Guidance | None:
    match source.guide:
        case Guided(note=note, topic=topic):
            return Guidance(
                rule=source.rule,
                topic=topic,
                instruction=note,
                failing=source.failing,
                passing=source.passing,
            )
        case Unguided():
            return None
        case _:
            assert_never(source.guide)


def grouped(
    rules: Sequence[RuleSource],
) -> FrozenOrderedDict[Topic, FrozenList[Guidance]]:
    found = FrozenOrderedDict(
        (guidance.rule, guidance)
        for source in reversed(rules)
        if (guidance := guidance_of(source)) is not None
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
) -> FrozenList[Skill]:
    languages = FrozenOrderedSet((
        *(source.language for source in rules),
        *profiles,
    ))
    return FrozenList(
        Skill(
            name=skill_name(language),
            language=language,
            guidance=grouped(
                FrozenList(
                    source for source in rules if source.language == language
                )
            ),
            profiles=FrozenList(profiles.get(language, ())),
        )
        for language in languages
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


def topic_lines(topic: Topic, *, members: Sequence[Guidance]) -> Iterator[str]:
    yield f"## {topic.name.replace('_', ' ').capitalize()}"
    yield ""
    yield from (f"- {each.instruction} (`{each.rule}`)" for each in members)
    yield ""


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
    for members in skill.guidance.values():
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
