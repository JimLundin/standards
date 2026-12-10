from pathlib import Path
lazy from collections.abc import Callable, Iterable

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.results import Err, Result

from checks.base.exceptions import EXCEPTIONS, ExceptionDocument, load
from checks.base.schema import Malformed
from checks.base.values import Outcome, Verdict
from checks.plan.verdicts import verdict_of
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.runner import log_of
lazy from checks.base.exceptions import Exceptions
lazy from checks.plan.declaration import Context

type Judge = Callable[[], Result[Outcome, Malformed]]


class UnreadableError(ValueError):
    def __init__(self, path: str, *, error: UnicodeDecodeError) -> None:
        super().__init__(
            f"{path} is not UTF-8: {error.reason} at byte {error.start}"
        )


def read(root: str, *, path: str) -> str | None:
    found = Path(root, path)
    if not found.is_file():
        return None
    try:
        return found.read_bytes().decode().replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        raise UnreadableError(path, error=error) from None


def texts(root: str, *, paths: Iterable[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, text)
        for path in FrozenOrderedSet(paths)
        if (text := read(root, path=path)) is not None
    )


def exceptions_at(root: str) -> Exceptions:
    return load(
        optional(
            decode_toml,
            text=read(root, path=EXCEPTIONS),
            schema=ExceptionDocument,
        )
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


def guarded[T](produce: Callable[[], T]) -> T | Malformed:
    try:
        return produce()
    except UnreadableError as error:
        return Malformed(message=str(error))


def guarded_result[T](
    produce: Callable[[], Result[T, Malformed]],
) -> Result[T, Malformed]:
    found = guarded(produce)
    return Err(error=found) if isinstance(found, Malformed) else found


def applied(context: Context, *, check: str, judge: Judge) -> Outcome | Verdict:
    found = guarded_result(judge)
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
