from ordered import FrozenList

from checks.runtime.process import run
lazy from checks.runtime.process import ProcessResult

IDENTITY = FrozenList((
    "-c",
    "user.name=standards",
    "-c",
    "user.email=checks@standards.invalid",
))


def git(directory: str, *arguments: str) -> ProcessResult:
    return run("git", "-C", directory, *IDENTITY, *arguments)
