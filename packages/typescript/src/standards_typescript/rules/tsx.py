from re import IGNORECASE, MULTILINE
from re import compile as regex
from typing import Final

TYPESCRIPT: Final = regex(r"^language: *typescript *$", IGNORECASE | MULTILINE)


def tsx_twin(rule: str) -> str:
    return TYPESCRIPT.sub("language: tsx", rule)
