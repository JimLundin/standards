from typing import Final, Literal, final
lazy from collections.abc import Mapping

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from checks.base.values import any_match

type Side = Literal["sources", "tests"]
type Language = str

SIDES: Final[FrozenOrderedDict[str, Side]] = FrozenOrderedDict({
    "sources": "sources",
    "tests": "tests",
})
OTHER: Final[FrozenOrderedDict[Side, Side]] = FrozenOrderedDict({
    "sources": "tests",
    "tests": "sources",
})
TEST_FOLDERS: Final = FrozenList((
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
))


@final
@record
class Files:
    files: FrozenList[str]
    tests: FrozenList[str]

    def holds(self, path: str) -> bool:
        return any_match(path, globs=self.files)

    def side(self, path: str) -> Side | None:
        if not self.holds(path):
            return None
        return "tests" if any_match(path, globs=tests_of(self)) else "sources"


type Languages = Mapping[Language, Files]


def tests_of(files: Files) -> FrozenList[str]:
    return TEST_FOLDERS + files.tests


def language_of(path: str, *, languages: Languages) -> Language | None:
    return next(
        (name for name, files in languages.items() if files.holds(path)), None
    )


def side_of(path: str, *, languages: Languages) -> Side | None:
    language = language_of(path, languages=languages)
    if language is None:
        return None
    return languages[language].side(path)
