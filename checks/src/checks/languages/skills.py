from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Final, NotRequired, TypedDict, final
lazy from collections.abc import Iterator, Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.record import record
from std.result import Ok
from std.schema import JsonValue

from checks.base import ast_grep
from checks.base.exceptions import RuleId
from checks.base.globs import ANY_DEPTH
from checks.base.guidance import Guided, Topic
from checks.plan import skills
from checks.plan.command_checks import CHECKS_TOML
from checks.plan.parts import load
from checks.plan.skills import (
    REPOSITORY,
    Missing,
    RuleSource,
    Snippet,
    Unguided,
    generated,
)
from checks.rules.repository.guidance import GUIDED
from checks.runtime.decoder import decode_yaml
from checks.runtime.schemas import decode_parts
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.sides import Language
lazy from checks.plan.skills import Guide, Profile
lazy from checks.runtime.package import Loader, Teaching

HIDDEN: Final = FrozenOrderedSet(("hint", "off"))
TOPICS: Final = FrozenOrderedDict((topic.value, topic) for topic in Topic)
RULE_FILES: Final = "rules/*.yml"


class RuleMetadata(TypedDict, extra_items=JsonValue):
    topic: NotRequired[str]


class GuidedRule(TypedDict, extra_items=JsonValue):
    id: str
    severity: NotRequired[str]
    note: NotRequired[str]
    metadata: NotRequired[RuleMetadata]


class RuleCases(TypedDict, extra_items=JsonValue):
    valid: NotRequired[Sequence[str]]
    invalid: NotRequired[Sequence[str]]


@final
@record
class Taught:
    sources: FrozenList[RuleSource]
    profiles: FrozenOrderedDict[Language, FrozenList[Profile]]
    reads: FrozenList[Path]


def text_of(path: Path) -> str:
    return path.read_bytes().decode() if path.is_file() else ""


def guide_of(note: str | None, *, topic: Topic | None) -> Guide:
    if note and topic is not None:
        return Guided(note=note, topic=topic)
    return Unguided(
        missing=FrozenOrderedSet(
            missing
            for missing, absent in (
                (Missing.NOTE, not note),
                (Missing.TOPIC, topic is None),
            )
            if absent
        )
    )


def first(cases: Sequence[str] | None) -> Snippet | None:
    match cases:
        case [code, *_]:
            return Snippet(code=code)
        case _:
            return None


def cases_of(rule: Path) -> RuleCases:
    path = Path(ast_grep.case_of(PurePosixPath(rule.as_posix())))
    match decode_yaml(text_of(path), schema=RuleCases):
        case Ok(found):
            return found
        case _:
            return RuleCases()


def rule_source(rule: Path, *, language: Language) -> RuleSource | None:
    match decode_yaml(text_of(rule), schema=GuidedRule):
        case Ok(found) if found.get("severity", "error") not in HIDDEN:
            cases = cases_of(rule)
            topic = found.get("metadata", RuleMetadata()).get("topic", "")
            return RuleSource(
                rule=RuleId(found["id"]),
                language=language,
                origin=rule.as_posix(),
                guide=guide_of(found.get("note"), topic=TOPICS.get(topic)),
                failing=first(cases.get("invalid")),
                passing=first(cases.get("valid")),
            )
        case _:
            return None


def rule_files(configs: Sequence[str]) -> FrozenList[Path]:
    return FrozenList(
        rule
        for config in configs
        for rule in sorted(Path(config).parent.glob(RULE_FILES))
    )


def guided_sources(
    guided: Mapping[RuleId, Guided], *, language: Language
) -> Iterator[RuleSource]:
    yield from (
        RuleSource(
            rule=rule,
            language=language,
            origin=f"the {language} checks",
            guide=guide,
        )
        for rule, guide in guided.items()
    )


def taught_sources(
    teaching: Teaching, *, language: Language
) -> FrozenList[RuleSource]:
    return FrozenList((
        *(
            source
            for rule in rule_files(teaching.configs)
            if (source := rule_source(rule, language=language)) is not None
        ),
        *guided_sources(teaching.guided, language=language),
    ))


def disabled(exceptions: Exceptions) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        entry.rule
        for entry in exceptions.entries
        if str(entry.path) == ANY_DEPTH and entry.whole_path()
    )


def enabled_languages(
    folder: str, *, loaders: Mapping[str, Loader]
) -> FrozenList[Language]:
    text = text_of(Path(folder, CHECKS_TOML))
    if not text:
        return FrozenList()
    found = load(decode_parts(text), languages=FrozenList(loaders))
    return FrozenList(FrozenOrderedSet(part.language for part in found.entries))


def teachings(
    folder: str, *, standards: str, loaders: Mapping[str, Loader]
) -> FrozenOrderedDict[Language, Teaching]:
    return FrozenOrderedDict(
        (language, loaded.value.teaching(standards))
        for language in enabled_languages(folder, loaders=loaders)
        if isinstance(loaded := loaders[language](), Ok)
    )


def taught(
    folder: str,
    *,
    standards: str,
    loaders: Mapping[str, Loader],
    exceptions: Exceptions,
) -> Taught:
    found = teachings(folder, standards=standards, loaders=loaders)
    if not found:
        return Taught(
            sources=FrozenList(),
            profiles=FrozenOrderedDict(),
            reads=FrozenList(),
        )
    off = disabled(exceptions)
    sources = FrozenList(
        source
        for source in (
            *(
                source
                for language, teaching in found.items()
                for source in taught_sources(teaching, language=language)
            ),
            *guided_sources(GUIDED, language=REPOSITORY),
        )
        if source.rule not in off
    )
    return Taught(
        sources=sources,
        profiles=FrozenOrderedDict({
            **{
                language: teaching.profiles
                for language, teaching in found.items()
            },
            REPOSITORY: FrozenList[Profile](),
        }),
        reads=FrozenList(
            path
            for teaching in found.values()
            for rule in rule_files(teaching.configs)
            for path in (
                rule,
                Path(ast_grep.case_of(PurePosixPath(rule.as_posix()))),
            )
        )
        + FrozenList(
            Path(source)
            for teaching in found.values()
            for source in teaching.sources
        ),
    )


def wanted(found: Taught) -> FrozenOrderedDict[PurePosixPath, str]:
    return FrozenOrderedDict(
        written
        for skill in skills.skills(found.sources, profiles=found.profiles)
        for written in skills.rendered(skill).items()
    )


def committed(
    folder: str, *, paths: Sequence[str]
) -> FrozenOrderedDict[PurePosixPath, str]:
    return FrozenOrderedDict(
        (path, text_of(Path(folder, path)))
        for path in map(PurePosixPath, paths)
        if generated(path)
    )


def on_disk(folder: str) -> FrozenList[str]:
    root = Path(folder)
    return FrozenList(
        path.relative_to(root).as_posix()
        for path in sorted(Path(root, skills.SKILLS).glob("*/**/*"))
        if path.is_file()
    )


def written(
    folder: str, *, wanted: Mapping[PurePosixPath, str]
) -> FrozenList[PurePosixPath]:
    stale = FrozenList(
        path
        for path in committed(folder, paths=on_disk(folder))
        if path not in wanted
    )
    for path in stale:
        Path(folder, path).unlink()
    changed = FrozenList(
        path
        for path, text in wanted.items()
        if text_of(Path(folder, path)) != text
    )
    for path in changed:
        target = Path(folder, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_bytes(wanted[path].encode())
    return stale + changed


def unguided_lines(found: Taught, *, folder: str) -> FrozenList[str]:
    return skills.unguided(
        FrozenList(
            replace(source, origin=shown(source.origin, folder=folder))
            for source in found.sources
        )
    )


def shown(origin: str, *, folder: str) -> str:
    path = Path(origin)
    root = Path(folder).resolve()
    return (
        path.resolve().relative_to(root).as_posix()
        if path.is_absolute() and path.resolve().is_relative_to(root)
        else origin
    )
