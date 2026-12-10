from functools import partial
from hashlib import sha256
from pathlib import Path
lazy from collections.abc import Sequence

from checks.base.exceptions import EXCEPTIONS
from checks.base.git_index import project_entries
from checks.base.schema import Malformed, all_valid, valid_by_key
from checks.base.sides import language_of
from checks.gates.judging import guarded, texts
from checks.plan.keys import filed
from checks.plan.units import digest, fingerprint
from checks.runtime.process import invoked
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.values import Outcome
lazy from checks.plan.declaration import Context

from standards_python.gates.sourced import (
    PYPROJECT,
    declared_exceptions,
    pyproject_loaded,
)
from standards_python.rules import purity
from standards_python.rules.dependencies import (
    dependency_roots,
    workspace_sourced,
)


def workspace_members(
    context: Context,
) -> Result[FrozenOrderedDict[str, str], Malformed]:
    found = invoked(context, argv=("uv", "workspace", "list", "--paths"))
    listed = found.stdout.decode().splitlines() if found.status == 0 else ()
    loaded = valid_by_key(
        FrozenOrderedDict(
            (path, pyproject_loaded(path)) for path in listed if path
        )
    )
    if isinstance(loaded, Err):
        return loaded
    return Ok(
        value=FrozenOrderedDict(
            (declared.project.name, path)
            for path, declared in loaded.value.items()
        )
    )


def dependencies(context: Context) -> Result[FrozenList[Path], Malformed]:
    root = context.project
    own = pyproject_loaded(root)
    if isinstance(own, Err):
        return own
    members = (
        workspace_members(context)
        if workspace_sourced(own.value)
        else Ok(value=FrozenOrderedDict[str, str]())
    )
    if isinstance(members, Err):
        return members
    return Ok(
        value=FrozenList(
            Path(root, found)
            for found in dependency_roots(own.value, members=members.value)
        )
    )


def trusted_cores(context: Context) -> Result[FrozenList[str], Malformed]:
    found = dependencies(context)
    if isinstance(found, Err):
        return found
    loaded = all_valid(
        FrozenList(
            pyproject_loaded(dependency.as_posix())
            for dependency in found.value
        )
    )
    if isinstance(loaded, Err):
        return loaded
    return Ok(
        value=FrozenList(
            module
            for declared in loaded.value
            for module in purity.core_modules(declared)
        )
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
    found = guarded(partial(dependencies, context))
    if isinstance(found, Malformed | Err):
        return None
    return digest((
        python_inputs(context),
        *(
            sha256(pyproject.read_bytes()).hexdigest()
            for dependency in found.value
            if (pyproject := dependency / PYPROJECT).is_file()
        ),
    ))


def pure(
    context: Context, *, files: Sequence[str]
) -> Result[Outcome, Malformed]:
    root = context.project
    declared = pyproject_loaded(root)
    if isinstance(declared, Err):
        return declared
    exceptions = declared_exceptions(root)
    if isinstance(exceptions, Err):
        return exceptions
    trusted = trusted_cores(context)
    if isinstance(trusted, Err):
        return trusted
    return Ok(
        value=purity.run(
            declared.value,
            sources=texts(root, paths=files),
            exceptions=exceptions.value,
            trusted=trusted.value,
        )
    )
