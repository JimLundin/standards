from typing import Final
lazy from collections.abc import Mapping
lazy from pathlib import Path

from standards_runtime.collections import FrozenOrderedDict

from checks.plan.budget import durations_of, durations_text, place_of
from checks.runtime.cache import cache_root
from checks.runtime.git import origin_of, prefix_of, top
lazy from checks.runtime.git import Repository
lazy from checks.runtime.package import Run

FOLDER: Final = "durations"


def location(repo: Repository | None, *, run: Run) -> Path:
    project, language = run.project, run.package.language
    folder = cache_root(run.environment) / FOLDER
    if repo is None:
        return folder / place_of(project, prefix="", language=language)
    return folder / place_of(
        origin_of(repo),
        prefix=prefix_of(top(repo), directory=project),
        language=language,
    )


def remembered(path: Path) -> FrozenOrderedDict[str, int]:
    try:
        return durations_of(path.read_text(encoding="utf-8"))
    except OSError:
        return FrozenOrderedDict()


def remember(path: Path, *, lasted: Mapping[str, int]) -> None:
    written = path.with_name(f"{path.name}.{id(lasted)}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = written.write_text(durations_text(lasted), encoding="utf-8")
        _ = written.replace(path)
    except OSError:
        return
