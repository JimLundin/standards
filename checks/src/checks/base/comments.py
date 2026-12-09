from dataclasses import dataclass, field
from typing import Literal, final

from standards_runtime.ordered import FrozenList

type Kind = Literal["line", "block", "doc", "docstring"]


@final
@dataclass(frozen=True, slots=True)
class Comment:
    line: int
    kind: Kind
    text: str
    precedes: str = ""


@final
@dataclass(frozen=True, slots=True)
class Attribute:
    line: int
    name: str
    arguments: str


@final
@dataclass(frozen=True, slots=True)
class Source:
    text: str
    comments: FrozenList[Comment]
    attributes: FrozenList[Attribute] = field(default_factory=FrozenList)
    complete: bool = False
    syntax: object = field(default=None, compare=False, repr=False)
