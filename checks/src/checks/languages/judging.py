from pathlib import Path
lazy from collections.abc import Callable, Iterable

from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.decode import decode_toml, optional
from std.result import Err, Ok, Result
from std.schema import Malformed

from checks.base.exceptions import EXCEPTIONS, load
from checks.base.values import Outcome, Verdict
from checks.plan import end_to_end
from checks.plan.command_checks import CHECKS_TOML
from checks.plan.declaration import UnreadableError
from checks.plan.end_to_end import EndToEnd
from checks.plan.verdicts import verdict_of
from checks.runtime.git import untracked
from checks.runtime.runner import log_of
from checks.runtime.schemas import ChecksDocument, ExceptionDocument
lazy from checks.base.exceptions import Exceptions
lazy from checks.plan.declaration import Context

type Judge = Callable[[], Result[Outcome, Malformed]]


def readable(root: str, *, path: str) -> Result[str | None, UnreadableError]:
    found = Path(root, path)
    if not found.is_file():
        return Ok(value=None)
    try:
        return Ok(value=found.read_bytes().decode().replace("\r\n", "\n"))
    except UnicodeDecodeError as error:
        return Err(error=UnreadableError(path=path, cause=error))


def read(root: str, *, path: str) -> str | None:
    found = readable(root, path=path)
    if isinstance(found, Err):
        raise found.error
    return found.value


def readable_texts(
    root: str, *, paths: Iterable[str]
) -> Result[FrozenOrderedDict[str, str], UnreadableError]:
    found = FrozenOrderedDict(
        (path, readable(root, path=path)) for path in FrozenOrderedSet(paths)
    )
    failed = next(
        (loaded for loaded in found.values() if isinstance(loaded, Err)), None
    )
    if failed is not None:
        return failed
    return Ok(
        value=FrozenOrderedDict(
            (path, loaded.value)
            for path, loaded in found.items()
            if isinstance(loaded, Ok) and loaded.value is not None
        )
    )


def texts(root: str, *, paths: Iterable[str]) -> FrozenOrderedDict[str, str]:
    found = readable_texts(root, paths=paths)
    if isinstance(found, Err):
        raise found.error
    return found.value


def exceptions_at(root: str) -> Exceptions:
    return load(
        optional(
            decode_toml,
            text=None
            if untracked(root, name=EXCEPTIONS)
            else read(root, path=EXCEPTIONS),
            schema=ExceptionDocument,
        )
    )


def end_to_end_at(context: Context) -> EndToEnd:
    snapshot = context.snapshot
    if isinstance(snapshot, Err):
        return EndToEnd(suites=FrozenList(), problems=FrozenList())
    taken = snapshot.value
    loaded = end_to_end.load(
        optional(
            decode_toml,
            text=None
            if untracked(taken.root, name=CHECKS_TOML)
            else read(taken.root, path=CHECKS_TOML),
            schema=ChecksDocument,
        ),
        files=FrozenOrderedSet(entry.path for entry in taken.worktree),
    )
    return EndToEnd(
        suites=end_to_end.within(loaded, prefix=taken.prefix),
        problems=loaded.problems,
    )


def told(context: Context, *, check: str, outcome: Outcome) -> Verdict:
    with Path(log_of(context, name=check)).open("ab") as log:
        _ = log.write("".join(f"{line}\n" for line in outcome.lines).encode())
    return verdict_of(outcome.status, findings=outcome.findings)


def undecoded(context: Context, *, check: str, error: Malformed) -> Verdict:
    return told(
        context,
        check=check,
        outcome=Outcome(
            lines=FrozenList((f"{check}: {error.message}",)), status=1
        ),
    )


def applied(context: Context, *, check: str, judge: Judge) -> Outcome | Verdict:
    found = judge()
    if isinstance(found, Err):
        return undecoded(context, check=check, error=found.error)
    outcome = found.value
    for path, text in outcome.writes.items():
        target = Path(context.project, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_bytes(text.encode())
    return outcome


def ruled(context: Context, *, check: str, judge: Judge) -> Verdict:
    found = applied(context, check=check, judge=judge)
    if isinstance(found, Verdict):
        return found
    return told(context, check=check, outcome=found)
