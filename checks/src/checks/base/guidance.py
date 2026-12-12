from enum import StrEnum, auto
from typing import final

from std.record import record


class Topic(StrEnum):
    NAMING = auto()
    IMMUTABILITY = auto()
    CONTROL_FLOW = auto()
    FUNCTIONS = auto()
    TYPES = auto()
    ERRORS = auto()
    IMPORTS = auto()
    LAYERS = auto()
    COLLECTIONS = auto()
    TEXT = auto()
    TESTS = auto()
    COMMENTS = auto()
    MODULES = auto()


class Reach(StrEnum):
    EVERYWHERE = auto()
    CORE = auto()


@final
@record
class Guided:
    note: str
    topic: Topic
    reach: Reach = Reach.EVERYWHERE


def topic_named(text: str) -> Topic | None:
    return next((topic for topic in Topic if spelled(topic) == text), None)


def spelled(topic: Topic) -> str:
    return topic.replace("_", "-")
