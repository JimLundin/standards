from hashlib import sha256
from pathlib import Path
lazy from collections.abc import Sequence

from checks.base.exceptions import EXCEPTIONS
from checks.base.git_index import project_entries
from checks.base.schema import InvalidInputError
from checks.base.sides import language_of
from checks.gates.judging import texts
from checks.plan.keys import filed
from checks.plan.units import digest, fingerprint
from checks.runtime.process import invoked
from standards_runtime.collections import FrozenList, FrozenOrderedDict
lazy from checks.base.values import Outcome
lazy from checks.plan.declaration import Context

from standards_python.gates.sourced import (
    PYPROJECT,
    declared_exceptions,
    pyproject_at,
)
from standards_python.rules import purity
from standards_python.rules.dependencies import (
    dependency_roots,
    workspace_sourced,
)
from standards_python.rules.pyproject import load_pyproject


def workspace_members(context: Context) -> FrozenOrderedDict[str, str]:
    found = invoked(context, argv=("uv", "workspace", "list", "--paths"))
    listed = found.stdout.decode().splitlines() if found.status == 0 else ()
    return FrozenOrderedDict(
        (load_pyproject(pyproject_at(path)).project.name, path)
        for path in listed
        if path
    )


def dependencies(context: Context) -> FrozenList[Path]:
    root = context.project
    own = pyproject_at(root)
    members = (
        workspace_members(context)
        if workspace_sourced(own)
        else FrozenOrderedDict[str, str]()
    )
    return FrozenList(
        Path(root, found) for found in dependency_roots(own, members=members)
    )


def trusted_cores(context: Context) -> FrozenList[str]:
    return FrozenList(
        module
        for dependency in dependencies(context)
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
        found = dependencies(context)
    except InvalidInputError:
        return None
    return digest((
        python_inputs(context),
        *(
            sha256(pyproject.read_bytes()).hexdigest()
            for dependency in found
            if (pyproject := dependency / PYPROJECT).is_file()
        ),
    ))


def pure(context: Context, *, files: Sequence[str]) -> Outcome:
    root = context.project
    return purity.run(
        pyproject_at(root),
        sources=texts(root, paths=files),
        exceptions=declared_exceptions(root),
        trusted=trusted_cores(context),
    )
