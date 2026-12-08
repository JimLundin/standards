import re

TYPESCRIPT = re.compile(
    r"^language: *typescript *$", re.IGNORECASE | re.MULTILINE
)


def tsx_twin(rule: str) -> str:
    return TYPESCRIPT.sub("language: tsx", rule)
