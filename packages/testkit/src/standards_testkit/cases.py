from pathlib import Path
lazy from collections.abc import Callable, Mapping

from checks.runtime.git import listed, repository
from ordered.types import FrozenOrderedDict
lazy from checks.base.values import Outcome

from standards_testkit.catalogued import Recorded, reported, within
lazy from standards_testkit.catalogued import Case, Ran


def recording(path: Path, status: int = 0) -> Recorded:
    return Recorded(path.read_text(encoding="utf-8"), status)


def example_files(example: Path) -> FrozenOrderedDict[str, str]:
    repo = repository(str(example))
    if repo is None:
        return FrozenOrderedDict()
    folder = example.resolve().relative_to(Path(repo.workdir).resolve())
    return FrozenOrderedDict(
        (path, (example / path).read_bytes().decode())
        for path in within(folder.as_posix(), listed(repo.workdir))
    )


def laid(example: Path, case: Case) -> FrozenOrderedDict[str, str]:
    return example_files(example) | FrozenOrderedDict(case.files)


def ran(
    case: Case,
    project: Mapping[str, str],
    judge: Callable[[Case, Mapping[str, str]], Outcome],
) -> Ran:
    return reported(judge(case, project))
