from typing import TYPE_CHECKING

from ordered.types import FrozenOrderedSet

from checks.base.exceptions import RECORD_FORMAT, Issue

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

TRIMS = FrozenOrderedSet(("strip", "rstrip", "trim", "trim_end", "trimEnd"))
JOINS = FrozenOrderedSet(("join",))
SPLITS = FrozenOrderedSet((
    "split",
    "splitn",
    "rsplit",
    "split_once",
    "rsplit_once",
))
DELIMITERS = FrozenOrderedSet((",", "|", ";", ":", "=", "\t", r"\t"))


def record_format_issues(lines: Mapping[str, Sequence[int]]) -> Iterator[Issue]:
    for file, found in lines.items():
        yield from (
            Issue(
                f"{file}:{line}",
                (
                    "[record-format] handwritten delimited file record;"
                    " fix: use a codec with a declared record type"
                ),
                RECORD_FORMAT,
            )
            for line in sorted(FrozenOrderedSet(found))
        )
