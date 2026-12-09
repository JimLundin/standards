import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.plan.declaration import Finished, Invocation, Tools
from checks.plan.verdicts import NOT_STARTED
lazy from checks.plan.declaration import Command, Context

type ProcessResult = subprocess.CompletedProcess[str]


class TimedOutError(Exception):
    command: str
    seconds: float

    def __init__(self, command: str, seconds: float) -> None:
        super().__init__(f"{command} timed out after {seconds:g}s")
        self.command = command
        self.seconds = seconds


def run(
    *arguments: str,
    cwd: str | None = None,
    stdin: str | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> ProcessResult:
    try:
        return subprocess.run(
            arguments,
            input=stdin,
            capture_output=True,
            text=True,
            cwd=cwd,
            env=env,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        program, *_ = arguments
        raise TimedOutError(program, error.timeout) from error


def pipe(payload: bytes, *arguments: str) -> int:
    return subprocess.run(arguments, input=payload, check=False).returncode


def started(invocation: Invocation) -> Finished:
    merged = invocation.merged
    try:
        done = subprocess.run(
            invocation.argv,
            input=invocation.stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merged else subprocess.PIPE,
            cwd=invocation.cwd,
            env=invocation.env,
            check=False,
        )
    except OSError as error:
        told = f"{error}\n".encode()
        return (
            Finished(NOT_STARTED, told)
            if merged
            else Finished(NOT_STARTED, stderr=told)
        )
    return Finished(done.returncode, done.stdout, done.stderr or b"")


def located(program: str, environment: Mapping[str, str]) -> str | None:
    return shutil.which(program, path=environment.get("PATH"))


SUBPROCESSES: Final = Tools(started, located)


def script(name: str) -> str | None:
    return located(name, {"PATH": str(Path(sys.executable).parent)})


def present(program: str, environment: Mapping[str, str]) -> bool:
    return located(program, environment) is not None


def removed(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def invoked(
    context: Context,
    argv: Sequence[str],
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    *,
    merged: bool = False,
) -> Finished:
    return context.tools.run(
        Invocation(
            FrozenList(argv),
            cwd if cwd is not None else context.project,
            context.environment | FrozenOrderedDict(env or {}),
            merged=merged,
        )
    )


def kept(path: str, text: bytes, mode: str = "ab") -> None:
    with Path(path).open(mode) as output:
        _ = output.write(text)


def logged(tools: Tools, command: Command, log: str) -> int:
    done = tools.run(
        Invocation(command.argv, command.cwd, command.env, merged=True)
    )
    kept(log, done.stdout, "wb")
    return done.status


def appended(
    context: Context,
    argv: Sequence[str],
    log: str,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    done = invoked(context, argv, cwd, env, merged=True)
    kept(log, done.stdout)
    return done.status


def captured(
    context: Context,
    argv: Sequence[str],
    output: str,
    log: str,
    env: Mapping[str, str] | None = None,
) -> int:
    done = invoked(context, argv, env=env)
    kept(output, done.stdout, "wb")
    kept(log, done.stderr)
    return done.status
