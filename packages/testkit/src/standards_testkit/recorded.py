from functools import reduce
from json import dumps
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import closed_record
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

PROJECT: Final = "/project"
LOGS: Final = "/logs"


@final
@closed_record
@record
class Output:
    status: int
    text: str


@final
@closed_record
@record
class Recording:
    tools: Mapping[str, str]
    outputs: Mapping[str, Output]


def encoded(recording: Recording) -> str:
    fields = FrozenOrderedDict({
        "tools": recording.tools,
        "outputs": FrozenOrderedDict({
            name: FrozenOrderedDict({
                "status": output.status,
                "text": output.text,
            })
            for name, output in recording.outputs.items()
        }),
    })
    return f"{dumps(fields, indent=2, sort_keys=True, default=dict)}\n"


def stale_pins(
    name: str,
    *,
    recording: Recording,
    versions: Mapping[str, str],
    command: str,
) -> FrozenList[str]:
    return FrozenList(
        " ".join((
            f"{name}: recorded with {pin}={version}, but tools.env pins",
            f"{pin}={versions.get(pin)}; fix: run {command}",
        ))
        for pin, version in recording.tools.items()
        if versions.get(pin) != version
    )


def basename(word: str) -> str:
    _, _, value = word.rpartition("=")
    _, _, name = value.rpartition("/")
    return name


def named(words: Sequence[object]) -> FrozenList[str]:
    return FrozenList(basename(word) for word in words if isinstance(word, str))


def portable(text: str, *, places: Mapping[str, str]) -> str:
    return reduce(
        lambda text, place: text.replace(*place), places.items(), text
    )


def recording_of(
    texts: Mapping[str, str],
    *,
    statuses: Mapping[str, int],
    outputs: Mapping[str, Sequence[str]],
    versions: Mapping[str, str],
) -> Recording:
    return Recording(
        tools=FrozenOrderedDict(
            (pin, versions.get(pin, ""))
            for name, pins in outputs.items()
            if name in texts
            for pin in pins
        ),
        outputs=FrozenOrderedDict(
            (name, Output(status=statuses.get(name, 0), text=text))
            for name, text in texts.items()
        ),
    )


def overlaid(
    baseline: Mapping[str, str],
    *,
    files: Mapping[str, str],
    removed: Sequence[str],
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, text)
        for path, text in (FrozenOrderedDict(baseline) | files).items()
        if path not in removed
    )


def edited(statuses: Mapping[str, int], *, kinds: int) -> FrozenList[str]:
    return FrozenList(
        path for path, status in statuses.items() if status & kinds
    )


def untouched(changed: Sequence[str]) -> None:
    if changed:
        message = f"the gate changed the files {', '.join(changed)}"
        raise RuntimeError(message)
