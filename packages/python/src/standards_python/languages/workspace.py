from functools import partial
from pathlib import Path
from typing import Final
lazy from collections.abc import Sequence

from checks.languages.judging import texts
from checks.plan.reads import ConfigCompanion, config_path
from checks.runtime.git import shown
from checks.runtime.process import invoked
from librarian.core.settings import ConfigKey, Item, KeyPath, Named
from librarian.core.tree import RepoPath, parse_path
from std.collections import FrozenList, FrozenOrderedDict
from std.result import Err, Ok, Result, collected
from std.schema import Malformed
lazy from checks.base.modules import ModuleName
lazy from checks.base.values import Outcome
lazy from checks.plan.declaration import Context
lazy from checks.plan.reads import Found, Locate
lazy from librarian.core.tree import File

from standards_python.languages.payloads import decode_lock, decode_pyproject
from standards_python.languages.sourced import (
    PYPROJECT,
    declared_exceptions,
    pyproject_loaded,
)
from standards_python.rules import purity
from standards_python.rules.dependencies import (
    dependency_roots,
    git_manifest,
    git_sourced,
    workspace_sourced,
)
from standards_python.rules.pyproject import GitPin, Pyproject, load_pyproject

LOCK: Final = "uv.lock"
GIT_DATABASES: Final = "git-v*/db/*"
DECLARED_CORE: Final = (
    config_path("tool", "importlinter"),
    config_path("tool", "standards", "pure"),
)


def workspace(context: Context) -> str:
    found = invoked(context, argv=("uv", "workspace", "dir"))
    root = found.stdout.decode().strip()
    return root if found.status == 0 and root else context.project


def lock_of(context: Context) -> Path:
    own = Path(context.project, LOCK)
    return own if own.is_file() else Path(workspace(context), LOCK)


def workspace_members(
    context: Context,
) -> Result[FrozenOrderedDict[str, str], Malformed]:
    found = invoked(context, argv=("uv", "workspace", "list", "--paths"))
    listed = found.stdout.decode().splitlines() if found.status == 0 else ()
    loaded = collected(
        Ok((path, declared.value))
        if isinstance(declared := pyproject_loaded(path), Ok)
        else declared
        for path in listed
        if path
    )
    if isinstance(loaded, Err):
        return loaded
    return Ok(
        FrozenOrderedDict(
            (declared.name, path) for path, declared in loaded.value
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
        else Ok(FrozenOrderedDict[str, str]())
    )
    if isinstance(members, Err):
        return members
    return Ok(
        FrozenList(
            Path(root, found)
            for found in dependency_roots(own.value, members=members.value)
        )
    )


def git_pins(context: Context) -> Result[FrozenList[GitPin], Malformed]:
    own = pyproject_loaded(context.project)
    if isinstance(own, Err):
        return own
    names = git_sourced(own.value)
    if not names:
        return Ok(FrozenList[GitPin]())
    lock = lock_of(context)
    text = lock.read_text(encoding="utf-8") if lock.is_file() else ""
    pins = decode_lock(text).failing_as(lambda error: error.at(str(lock)))
    if isinstance(pins, Err):
        return pins
    found = FrozenOrderedDict((pin.name, pin) for pin in pins.value)
    for name in names:
        if name not in found:
            return Err(
                Malformed(
                    message=(
                        f"git dependency `{name}` has no commit in {lock};"
                        " fix: run `uv lock`"
                    )
                )
            )
    return Ok(FrozenList(pin for pin in pins.value if pin.name in names))


def uv_cache(context: Context) -> str:
    found = invoked(context, argv=("uv", "cache", "dir"))
    return found.stdout.decode().strip() if found.status == 0 else ""


def git_pyproject(pin: GitPin, *, cache: str) -> Result[Pyproject, Malformed]:
    path = git_manifest(pin)
    databases = sorted(Path(cache).glob(GIT_DATABASES)) if cache else ()
    text = next(
        (
            found
            for database in databases
            if (found := shown(str(database), revision=pin.commit, path=path))
            is not None
        ),
        None,
    )
    if text is None:
        return Err(
            Malformed(
                message=(
                    f"git dependency `{pin.name}`: no {path} at {pin.commit}"
                    f" in uv's git cache `{cache}`; fix: run `uv sync`"
                )
            )
        )
    return load_pyproject(decode_pyproject(text.decode()), path=pin.name)


def trusted_cores(
    context: Context,
) -> Result[FrozenList[ModuleName], Malformed]:
    found = dependencies(context)
    if isinstance(found, Err):
        return found
    pins = git_pins(context)
    if isinstance(pins, Err):
        return pins
    cache = uv_cache(context) if pins.value else ""
    loaded = collected(
        FrozenList((
            *(
                pyproject_loaded(dependency.as_posix())
                for dependency in found.value
            ),
            *(git_pyproject(pin, cache=cache) for pin in pins.value),
        ))
    )
    if isinstance(loaded, Err):
        return loaded
    return Ok(
        FrozenList(
            module
            for declared in loaded.value
            for module in purity.core_modules(declared)
        )
    )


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
        purity.run(
            declared.value,
            sources=texts(root, paths=files),
            exceptions=exceptions.value,
            trusted=trusted.value,
        )
    )


def repo_path(path: Path, *, root: Path) -> RepoPath | None:
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        return None
    match parse_path(resolved.relative_to(root).as_posix()):
        case RepoPath() as found:
            return found
        case _:
            return None


def locked_entry(name: str) -> KeyPath:
    return KeyPath(
        parts=FrozenList((
            Named(name=ConfigKey("package")),
            Item(name=ConfigKey(name)),
        ))
    )


def trusted_sources(context: Context) -> FrozenList[Found]:
    snapshot = context.snapshot
    own = pyproject_loaded(context.project)
    found = dependencies(context)
    if (
        isinstance(snapshot, Err)
        or isinstance(own, Err)
        or isinstance(found, Err)
    ):
        return FrozenList()
    root = Path(snapshot.value.root).resolve()
    lock = repo_path(lock_of(context), root=root)
    return FrozenList((
        *(
            ConfigCompanion(path=path, under=under)
            for dependency in found.value
            if (path := repo_path(Path(dependency, PYPROJECT), root=root))
            is not None
            for under in DECLARED_CORE
        ),
        *(
            ConfigCompanion(path=lock, under=locked_entry(name))
            for name in git_sourced(own.value)
            if lock is not None
        ),
    ))


def every_file(_file: File, *, found: Sequence[Found]) -> FrozenList[Found]:
    return FrozenList(found)


def trusted_companions(context: Context) -> Locate:
    return partial(every_file, found=trusted_sources(context))
