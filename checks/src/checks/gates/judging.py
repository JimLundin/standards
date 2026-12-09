from pathlib import Path
lazy from collections.abc import Callable, Iterable

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)

from checks.base.exceptions import EXCEPTIONS, ExceptionDocument, load
from checks.base.schema import InvalidInputError
from checks.base.values import Outcome, Verdict
from checks.plan.verdicts import verdict_of
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.runner import log_of
lazy from checks.base.exceptions import Exceptions
lazy from checks.plan.declaration import Context

type Judge = Callable[[], Outcome]


def read(root: str, *, path: str) -> str | None:
    found = Path(root, path)
    if not found.is_file():
        return None
    try:
        return found.read_bytes().decode().replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        message = f"{path} is not UTF-8: {error.reason} at byte {error.start}"
        raise InvalidInputError(message) from None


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


def undecoded(
    context: Context, *, check: str, error: InvalidInputError
) -> Verdict:
    return told(
        context,
        check=check,
        outcome=Outcome(lines=FrozenList((f"{check}: {error}",)), status=1),
    )


def applied(context: Context, *, check: str, judge: Judge) -> Outcome | Verdict:
    try:
        outcome = judge()
    except InvalidInputError as error:
        return undecoded(context, check=check, error=error)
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
