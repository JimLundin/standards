from checks.runtime.git import git


def commit(directory: str, revision: str) -> str | None:
    resolved = git(
        directory,
        "rev-parse",
        "--verify",
        "--end-of-options",
        f"{revision}^{{commit}}",
    )
    return resolved.stdout.strip() if resolved.returncode == 0 else None
