from ordered.types import FrozenList

from checks.process import run
lazy from checks.process import ProcessResult

IDENTITY = FrozenList((
    "-c",
    "user.name=standards",
    "-c",
    "user.email=checks@standards.invalid",
))


def git(directory: str, *arguments: str) -> ProcessResult:
    return run("git", "-C", directory, *IDENTITY, *arguments)
