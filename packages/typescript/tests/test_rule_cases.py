import os
import shutil
from dataclasses import dataclass, replace
lazy from pathlib import Path

import pytest
from checks.runtime.process import run as started
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import ran
from standards_testkit.helpers import STANDARDS, gated
from standards_testkit.worktrees import repository
lazy from standards_testkit.catalogued import Case
lazy from standards_testkit.helpers import Gated

from tests.cases import CASES

CONFIG = STANDARDS / "packages/typescript/config"
EXAMPLE = CONFIG / "fixtures/compliant"
SHARED = FrozenList(("stryker.config.json", "tsconfig.base.json"))


@dataclass(frozen=True, slots=True)
class Installed:
    modules: Path
    cache: Path

    def gate(self, project: Path, *arguments: str) -> Gated:
        _ = shutil.copytree(
            self.modules,
            project / "node_modules",
            symlinks=True,
            copy_function=os.link,
        )
        return gated(
            "typescript",
            project,
            *arguments,
            environment={"STANDARDS_CACHE": str(self.cache)},
        )


@pytest.fixture(scope="session")
def installed(tmp_path_factory: pytest.TempPathFactory) -> Installed:
    root = tmp_path_factory.mktemp("typescript")
    for name in ("package.json", "package-lock.json", "packages"):
        source = EXAMPLE / name
        if source.is_dir():
            _ = shutil.copytree(source, root / name)
        else:
            _ = shutil.copyfile(source, root / name)
    done = started(
        "npm",
        "ci",
        "--no-audit",
        "--no-fund",
        "--loglevel=error",
        cwd=str(root),
    )
    assert done.returncode == 0, done.stderr
    return Installed(root / "node_modules", root / "cache")


def configured(case: Case) -> Case:
    shared = FrozenOrderedDict(
        (name, (CONFIG / name).read_text(encoding="utf-8")) for name in SHARED
    )
    return replace(case, files=shared | case.files)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_the_unit_finds_what_the_case_expects(
    case: Case,
    installed: Installed,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = repository(tmp_path, monkeypatch)
    found = ran(configured(case), EXAMPLE, project, installed.gate)
    assert found == case.expected
