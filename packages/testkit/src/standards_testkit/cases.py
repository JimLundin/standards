from pathlib import Path
lazy from collections.abc import Callable, Mapping

from checks.runtime.git import listed, repository
from standards_runtime.collections import FrozenOrderedDict
from standards_runtime.results import Err
lazy from checks.base.values import Outcome

from standards_testkit.catalogued import reported, within
lazy from standards_testkit.catalogued import Case, Ran


def example_files(example: Path) -> FrozenOrderedDict[str, str]:
    found = repository(str(example))
    if isinstance(found, Err):
        return FrozenOrderedDict()
    repo = found.value
    folder = example.resolve().relative_to(Path(repo.workdir).resolve())
    return FrozenOrderedDict(
        (path, (example / path).read_bytes().decode())
        for path in within(folder.as_posix(), paths=listed(repo))
    )


def ran(
    case: Case,
    *,
    project: Mapping[str, str],
    judge: Callable[[Case, Mapping[str, str]], Outcome],
) -> Ran:
    return reported(judge(case, project))
