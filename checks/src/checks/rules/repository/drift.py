from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.exceptions import Issue
from checks.base.schema import Malformed, Records, Schema, decoded

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.catalog import Catalog
    from checks.base.sides import Language


@dataclass(frozen=True, slots=True)
class Snapshot:
    files: FrozenList[str]
    project: FrozenOrderedDict[str, str]
    standards: FrozenOrderedDict[str, str]
    resolved: FrozenOrderedDict[str, str]
    records: Records = field(default_factory=FrozenOrderedDict)


@dataclass(frozen=True, slots=True)
class Configuration:
    language: Language
    project: FrozenList[str]
    standards: FrozenList[str]
    rules: Catalog
    slop: str = ""
    home: str = ""


def recorded[T](
    snapshot: Snapshot, schema: Schema[T], source: str | None
) -> T | Malformed | None:
    if source is not None:
        return decoded(snapshot.records, schema, source)
    return None


def drift(path: str, key: str, problem: str, fix: str) -> Issue:
    rule = f"drift:{key}"
    return Issue(
        path,
        (
            f"{problem}; fix: {fix}, or, if it can't apply, a `{rule}` exception"
            " with its reason"
        ),
        rule,
    )


def refusal(path: str, problem: str, fix: str) -> Issue:
    return Issue(path, f"{problem}; fix: {fix}")


def missing(
    path: str, key: str, standard: Sequence[str], project: Sequence[str]
) -> Iterator[Issue]:
    yield from (
        drift(
            path,
            f"{key}:{item}",
            f"{key} lacks `{item}`",
            f"add `{item}` to {key}",
        )
        for item in standard
        if item not in project
    )


def extra(
    path: str, key: str, project: Sequence[str], standard: Sequence[str]
) -> Iterator[Issue]:
    yield from (
        drift(
            path,
            f"{key}:{item}",
            f"{key} adds `{item}`",
            f"remove `{item}` from {key}",
        )
        for item in project
        if item not in standard
    )


def present(
    path: str, data: Mapping[str, object], keys: Sequence[str], prefix: str
) -> Iterator[Issue]:
    yield from hidden_settings(
        path, prefix, tuple((key, data.get(key)) for key in keys)
    )


def hidden_settings(
    path: str, prefix: str, settings: Sequence[tuple[str, object]]
) -> Iterator[Issue]:
    yield from (
        drift(
            path,
            f"{prefix}.{key}",
            f"{prefix}.{key} hides code from checks",
            f"remove {prefix}.{key}",
        )
        for key, value in settings
        if value
    )


def intensity(
    path: str,
    key: str,
    setting: str,
    standard: Mapping[str, int],
    project: Mapping[str, int],
) -> Iterator[Issue]:
    for name, value in standard.items():
        actual = project.get(name)
        if actual is None or actual < value:
            yield drift(
                path,
                f"{key}.{name}",
                f"{key} `{name}` runs fewer than {value} cases",
                f"set its {setting} to at least {value}",
            )
