import hashlib
from pathlib import Path
lazy from collections.abc import Sequence

from checks.base.exceptions import EXCEPTIONS
from checks.base.git_index import project_entries
from checks.base.schema import InvalidInputError
from checks.base.sides import language_of
from checks.gates.judging import exceptions_at, texts
from checks.plan.keys import filed
from checks.plan.units import digest, fingerprint
from checks.runtime.process import run
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.values import Outcome
lazy from checks.plan.declaration import Context

from standards_python.gates.sourced import PYPROJECT, pyproject_at
from standards_python.rules import purity
from standards_python.rules.dependencies import (
    dependency_roots,
    workspace_sourced,
)
from standards_python.rules.pyproject import load_pyproject


def workspace_members(project: str) -> FrozenOrderedDict[str, str]:
    try:
        found = run("uv", "workspace", "list", "--paths", cwd=project)
    except OSError:
        return FrozenOrderedDict()
    listed = found.stdout.splitlines() if found.returncode == 0 else ()
    return FrozenOrderedDict(
        (load_pyproject(pyproject_at(path)).project.name, path)
        for path in listed
        if path
    )


def dependencies(root: str) -> FrozenList[Path]:
    own = pyproject_at(root)
    members = (
        workspace_members(root)
        if workspace_sourced(own)
        else FrozenOrderedDict[str, str]()
    )
    return FrozenList(
        Path(root, found) for found in dependency_roots(own, members)
    )


def trusted_cores(root: str) -> FrozenList[str]:
    return FrozenList(
        module
        for dependency in dependencies(root)
        for module in purity.core_modules(pyproject_at(dependency.as_posix()))
    )


def python_inputs(context: Context) -> str:
    return fingerprint(
        filed(
            FrozenList(
                entry
                for entry in project_entries(context.snapshot)
                if language_of(entry.path) == "python"
                or entry.path in {PYPROJECT, EXCEPTIONS}
            )
        )
    )


def purity_inputs(context: Context) -> str | None:
    try:
        found = dependencies(context.project)
    except InvalidInputError:
        return None
    return digest((
        python_inputs(context),
        *(
            hashlib.sha256(pyproject.read_bytes()).hexdigest()
            for dependency in found
            if (pyproject := dependency / PYPROJECT).is_file()
        ),
    ))


def pure(root: str, files: Sequence[str]) -> Outcome:
    return purity.run(
        pyproject_at(root),
        texts(root, files),
        exceptions_at(root),
        trusted_cores(root),
    )
