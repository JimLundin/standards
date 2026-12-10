import sys
from pathlib import Path
from typing import Final, Unpack
lazy from collections.abc import Callable, Container, Mapping

from checks.base.exceptions import EXCEPTIONS
from checks.cli import languages
from checks.plan.declaration import NO_TOOLS, Context, Finished, Locate, Tools
from checks.runtime.git import worktree
from checks.runtime.shell import Shell
from standards_runtime.collections import FrozenList, FrozenOrderedDict
lazy from checks.plan.declaration import Environment, Invocation
lazy from checks.runtime.package import Loader

from standards_testkit.contexts import logs_of
from standards_testkit.helpers import (
    LANGUAGES,
    NO_ENVIRONMENT,
    PINS,
    STANDARDS,
    run_part,
)
from standards_testkit.worktrees import held, tracked_project

CALLS: Final = "calls"

type Faked = Callable[[Invocation], Finished]


def located(*missing: str) -> Locate:
    def locate(program: str, **_: Unpack[Environment]) -> str | None:
        return None if program in missing else program

    return locate


def cache_at(folder: Path) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({"XDG_CACHE_HOME": str(folder)})


def faked(run: Faked, *missing: str) -> Tools:
    return Tools(run=run, locate=located(*missing))


def printed(text: str = "", *, status: int = 0) -> Faked:
    return lambda _: Finished(status=status, stderr=text.encode())


AT_PINS: Final = faked(printed(" ".join(PINS.versions().values())))


def context(
    project: Path,
    *,
    logs: Path | None = None,
    tools: Tools = NO_TOOLS,
    environment: Mapping[str, str] = NO_ENVIRONMENT,
) -> Context:
    kept = logs_of(
        project, logs=logs, beside=(project.parent / "logs").is_dir()
    )
    return Context(
        project=str(project),
        standards=str(STANDARDS),
        pins=PINS,
        snapshot=worktree(str(project)),
        logs=str(kept),
        tools=tools,
        environment=FrozenOrderedDict(environment),
        languages=LANGUAGES,
    )


def shell(
    folder: Path,
    *,
    tools: Tools = AT_PINS,
    known: Mapping[str, Loader] | None = None,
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


def log(given: Context, *, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def recorded(project: Path, *, name: str) -> FrozenList[str]:
    return FrozenList(held(project.parent / name).splitlines())


def calls(project: Path) -> FrozenList[str]:
    return recorded(project, name=CALLS)


def reported_findings(
    language: str,
    *,
    root: Path,
    files: Mapping[str, str],
    rules: Container[str],
) -> FrozenList[str]:
    project = tracked_project(root, files=files)
    (result,) = run_part(language, "rules", project=project).checks
    return FrozenList(
        f"{found.path}:{found.line}: {found.rule}"
        for found in result.findings
        if found.rule in rules or found.path == EXCEPTIONS
    )
