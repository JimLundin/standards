import subprocess

type ProcessResult = subprocess.CompletedProcess[str]


def run(*arguments: str) -> ProcessResult:
    return subprocess.run(
        arguments, capture_output=True, text=True, check=False
    )
