import os
import shutil
import subprocess
import sys
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenOrderedDict

from checks.plan.verdicts import NOT_STARTED
lazy from checks.plan.declaration import Command

type ProcessResult = subprocess.CompletedProcess[str]


class TimedOutError(Exception):
    command: str
    seconds: float

    def __init__(self, command: str, seconds: float) -> None:
        super().__init__(f"{command} timed out after {seconds:g}s")
        self.command = command
        self.seconds = seconds


def inherited() -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(os.environ)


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


def output(
    *arguments: str, env: Mapping[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(arguments, capture_output=True, env=env, check=False)


def streamed(*arguments: str) -> int:
    return subprocess.run(arguments, check=False).returncode


def pipe(payload: bytes, *arguments: str) -> int:
    return subprocess.run(arguments, input=payload, check=False).returncode


def located(program: str, environment: Mapping[str, str]) -> str | None:
    return shutil.which(program, path=environment.get("PATH"))


def script(name: str) -> str | None:
    return located(name, {"PATH": str(Path(sys.executable).parent)})


def present(program: str, environment: Mapping[str, str]) -> bool:
    return located(program, environment) is not None


def copied(source: str, target: str) -> None:
    _ = shutil.copytree(source, target)


def removed(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def logged(command: Command, log: str) -> int:
    with Path(log).open("wb") as output:
        try:
            return subprocess.run(
                command.argv,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=command.env,
                cwd=command.cwd,
                check=False,
            ).returncode
        except OSError as error:
            _ = output.write(f"{error}\n".encode())
            return NOT_STARTED


def appended(
    argv: Sequence[str],
    cwd: str,
    log: str,
    env: Mapping[str, str] | None = None,
) -> int:
    with Path(log).open("ab") as output:
        try:
            return subprocess.run(
                argv,
                stdout=output,
                stderr=subprocess.STDOUT,
                cwd=cwd,
                env=env,
                check=False,
            ).returncode
        except OSError as error:
            _ = output.write(f"{error}\n".encode())
            return NOT_STARTED


def captured(
    argv: Sequence[str],
    cwd: str,
    output: str,
    log: str,
    env: Mapping[str, str] | None = None,
) -> int:
    with Path(output).open("wb") as printed, Path(log).open("ab") as errors:
        try:
            return subprocess.run(
                argv,
                stdout=printed,
                stderr=errors,
                cwd=cwd,
                env=env,
                check=False,
            ).returncode
        except OSError as error:
            _ = errors.write(f"{error}\n".encode())
            return NOT_STARTED


def printed(argv: Sequence[str], cwd: str) -> str:
    try:
        done = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=cwd,
            text=True,
            check=False,
        )
    except OSError as error:
        return str(error)
    return done.stdout.rstrip("\n")
