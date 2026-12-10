from dataclasses import field
from typing import Literal, final

from standards_runtime.collections import FrozenList
from standards_runtime.records import record

type Kind = Literal["line", "block", "doc", "docstring"]


@final
@record
class Comment:
    line: int
    kind: Kind
    text: str
    precedes: str = ""


@final
@record
class Attribute:
    line: int
    name: str
    arguments: str


@final
@record
class Source:
    text: str
    comments: FrozenList[Comment]
    attributes: FrozenList[Attribute] = field(default_factory=FrozenList)
    complete: bool = False
    syntax: object = field(default=None, compare=False, repr=False)
