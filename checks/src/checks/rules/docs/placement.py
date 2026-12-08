from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TypedDict
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import Malformed, Recoverable, TomlValue
from checks.base.values import normalized
lazy from checks.rules.docs.doc_links import Scope

FOLDER = "docs"
ROOT_FILES = FrozenOrderedSet((
    "README.md",
    "GLOSSARY.md",
    "PRINCIPLES.md",
    "COMPROMISES.md",
    "CHANGELOG.md",
    "AGENTS.md",
    "CLAUDE.md",
    "LICENSE.md",
))
DOCS_KEYS = FrozenOrderedSet(("folder", "files"))
WHERE = "checks.toml: [docs]"
README = "README.md"


@dataclass(frozen=True, slots=True)
class Placement:
    folder: str = FOLDER
    files: FrozenOrderedSet[str] = ROOT_FILES


@dataclass(frozen=True, slots=True)
class Placed:
    placement: Placement
    problems: FrozenList[str]


class DocsFields(TypedDict, total=False, extra_items=TomlValue):
    folder: Recoverable[str]
    files: Recoverable[Sequence[str]]


class DocsDocument(TypedDict, total=False, extra_items=TomlValue):
    docs: Recoverable[DocsFields]


def relative(path: object) -> bool:
    return (
        isinstance(path, str)
        and bool(path)
        and not path.startswith("/")
        and normalized(path) == path
        and ".." not in path.split("/")
    )


def field_problems(fields: DocsFields) -> Iterator[str]:
    unknown = ", ".join(sorted(key for key in fields if key not in DOCS_KEYS))
    if unknown:
        yield (
            f"{WHERE} has unknown keys: {unknown}; fix: remove them, keeping"
            " `folder` and `files`"
        )
    if "folder" in fields and not relative(fields.get("folder")):
        yield (
            f"{WHERE} `folder` is not a relative folder; fix: name one folder"
            ' from the root, such as `folder = "docs"`'
        )
    files = fields.get("files", ())
    if files is None or not all(map(relative, files)):
        yield (
            f"{WHERE} `files` must be a list of relative paths; fix: list"
            ' Markdown files from the root, such as `files = ["README.md"]`'
        )


def load(document: DocsDocument | Malformed | None) -> Placed:
    if isinstance(document, Malformed):
        return Placed(
            Placement(),
            FrozenList((
                f"checks.toml: {document.message}; fix: correct the TOML there",
            )),
        )
    fields = (document or DocsDocument()).get("docs", DocsFields())
    if fields is None:
        return Placed(
            Placement(),
            FrozenList((
                (
                    f"{WHERE} is not a table; fix: write it as `[docs]` with"
                    " `folder` and `files`"
                ),
            )),
        )
    problems = FrozenList(field_problems(fields))
    if problems:
        return Placed(Placement(), problems)
    files = fields.get("files")
    return Placed(
        Placement(
            str(fields.get("folder", FOLDER)),
            FrozenOrderedSet(files) if files is not None else ROOT_FILES,
        ),
        FrozenList(),
    )


def readme(part: str) -> str:
    return normalized(str(PurePosixPath(part) / README))


def misplaced(
    scope: Scope, placement: Placement, parts: Sequence[str]
) -> FrozenList[str]:
    allowed = (
        placement.files
        | FrozenOrderedSet(map(readme, parts))
        | FrozenOrderedSet((f"{scope.prefix}{README}",))
    )
    inside = f"{placement.folder}/"
    return FrozenList(
        (
            f"{source.removeprefix(scope.prefix)}: Markdown outside"
            f" `{inside}` and the root files; fix: move it into `{inside}`"
            " or an allowed root file, or delete it"
        )
        for source in scope.sources
        if source not in allowed and not source.startswith(inside)
    )


def misplacements(
    placed: Placed, scope: Scope, parts: Sequence[str]
) -> FrozenList[str]:
    return placed.problems or misplaced(scope, placed.placement, parts)
