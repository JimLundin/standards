import shutil
import subprocess
from pathlib import Path
lazy from collections.abc import Mapping

lazy from checks.plan.declaration import Command

type ProcessResult = subprocess.CompletedProcess[str]

NOT_STARTED = 127
SHELL = "bash"
RESOLVE = 'command -v -- "$1"'


def run(*arguments: str) -> ProcessResult:
    return subprocess.run(
        arguments, capture_output=True, text=True, check=False
    )


def pipe(payload: bytes, *arguments: str) -> int:
    return subprocess.run(arguments, input=payload, check=False).returncode


def present(program: str, environment: Mapping[str, str]) -> bool:
    return shutil.which(program, path=environment.get("PATH")) is not None


def resolved(program: str, environment: Mapping[str, str]) -> bool:
    try:
        found = subprocess.run(
            (SHELL, "-c", RESOLVE, SHELL, program),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            check=False,
        )
    except OSError:
        return False
    return found.returncode == 0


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
