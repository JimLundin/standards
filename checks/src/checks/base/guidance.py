from enum import StrEnum
from typing import final

from std.record import record


class Topic(StrEnum):
    NAMING = "naming"
    IMMUTABILITY = "immutability"
    CONTROL_FLOW = "control-flow"
    FUNCTIONS = "functions"
    TYPES = "types"
    ERRORS = "errors"
    IMPORTS = "imports"
    LAYERS = "layers"
    COLLECTIONS = "collections"
    TEXT = "text"
    TESTS = "tests"
    COMMENTS = "comments"
    MODULES = "modules"


@final
@record
class Guided:
    note: str
    topic: Topic
