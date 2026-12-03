lazy from collections.abc import Sequence

from ordered.types import FrozenList

NPX = FrozenList(("npx", "--no-install"))


def vitest_argv(config: str, check: str, report: str) -> FrozenList[str]:
    return FrozenList((
        *NPX,
        "vitest",
        "run",
        *((f"--config={config}",) if config else ()),
        "--mode",
        "full" if check == "test-release" else "fast",
        "--reporter=verbose",
        "--reporter=json",
        f"--outputFile.json={report}",
        "--includeTaskLocation",
    ))


def stryker_argv(config: str, flags: Sequence[str]) -> FrozenList[str]:
    return FrozenList((*NPX, "stryker", "run", config, *flags))
