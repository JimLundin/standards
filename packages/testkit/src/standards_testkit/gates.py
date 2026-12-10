import sys
from pathlib import Path
from typing import Final
lazy from collections.abc import Callable, Container, Mapping

from checks.base.exceptions import EXCEPTIONS
from checks.cli import languages
from checks.plan.declaration import NO_TOOLS, Context, Finished, Tools
from checks.runtime.git import worktree
from checks.runtime.pins import read_pins
from checks.runtime.shell import Shell
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.plan.declaration import Invocation
lazy from checks.runtime.package import Package

from standards_testkit.contexts import logs_of
from standards_testkit.helpers import NO_ENVIRONMENT, STANDARDS, gated
from standards_testkit.worktrees import held, tracked_project

PINS: Final = read_pins(STANDARDS).versions
CALLS: Final = "calls"

type Faked = Callable[[Invocation], Finished]


def located(*missing: str) -> Callable[[str, object], str | None]:
    def locate(program: str, _: object) -> str | None:
        return None if program in missing else program

    return locate


def faked(run: Faked, *missing: str) -> Tools:
    return Tools(run, located(*missing))


def printed(text: str = "", status: int = 0) -> Faked:
    return lambda _: Finished(status, stderr=text.encode())


AT_PINS: Final = faked(
    printed(" ".join(read_pins(STANDARDS).versions.values()))
)


def context(
    project: Path,
    logs: Path | None = None,
    tools: Tools = NO_TOOLS,
    *,
    environment: Mapping[str, str] = NO_ENVIRONMENT,
) -> Context:
    kept = logs_of(project, logs, beside=(project.parent / "logs").is_dir())
    return Context(
        str(project),
        str(STANDARDS),
        PINS,
        worktree(str(project)),
        str(kept),
        tools=tools,
        environment=FrozenOrderedDict(environment),
    )


def shell(
    folder: Path,
    tools: Tools = AT_PINS,
    known: Mapping[str, Callable[[], Package]] | None = None,
    *,
    environment: Mapping[str, str] = NO_ENVIRONMENT,
) -> Shell:
    return Shell(
        folder=str(folder),
        environment=FrozenOrderedDict(environment),
        tools=tools,
        home=STANDARDS,
        languages=FrozenOrderedDict(known)
        if known is not None
        else languages(),
        clock=lambda: 0.0,
        write=sys.stdout.write,
        tell=sys.stderr.write,
    )


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def recorded(project: Path, name: str) -> FrozenList[str]:
    return FrozenList(held(project.parent / name).splitlines())


def calls(project: Path) -> FrozenList[str]:
    return recorded(project, CALLS)


def unnamed(
    language: str, root: Path, files: Mapping[str, str], rules: Container[str]
) -> FrozenList[str]:
    project = tracked_project(root, files)
    (result,) = gated(language, project, "rules").units
    return FrozenList(
        f"{found.path}:{found.line}: {found.rule}"
        for found in result.findings
        if found.rule in rules or found.path == EXCEPTIONS
    )
