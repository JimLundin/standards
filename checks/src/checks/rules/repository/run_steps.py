from collections.abc import Mapping, Sequence
from itertools import takewhile
from pathlib import PurePosixPath
from re import compile as regex
from typing import Final, TypedDict, final

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record

from checks.base.schema import JsonValue, Malformed, Schema

RULE: Final = "workflows/run"
COMPOSITE: Final = "composite"
SHELL: Final = "bash"
EXPRESSION: Final = "${{"
REDIRECTS: Final = FrozenOrderedSet((">", ">>"))
OPERATOR: Final = regex(r"[();<>|&]+")
SINGLE: Final = r"'[^']*'"
DOUBLE: Final = r'"(?:\\.|[^"\\])*"'
WORD: Final = rf"""(?:{SINGLE}|{DOUBLE}|\\.|[^\s();<>|&'"\\])+"""
TOKEN: Final = regex(rf"""[();<>|&]+|{WORD}|['"]""")
QUOTES: Final = FrozenOrderedSet(("'", '"'))
KEYWORDS: Final = FrozenOrderedSet((
    "if",
    "for",
    "while",
    "until",
    "case",
    "select",
    "function",
    "{",
    "[[",
    "eval",
    "source",
    ".",
))
ASSIGNMENT: Final = regex(r"[A-Za-z_]\w*\+?=")
SUBSTITUTION: Final = regex(r"`|\$\(")
OPERATED: Final = regex(r"\$\{(?!\{|\w+\})")
SHELLS: Final = "bash|sh|zsh|dash|ksh|pwsh"
INTERPRETER: Final = regex(
    rf"(?:python|pypy|node|deno|bun|perl|ruby|php|{SHELLS})[\d.]*"
)
CODE_FLAGS: Final = FrozenOrderedSet(("-c", "-e", "-p", "--eval", "--print"))
FIX: Final = (
    "fix: run one command a line with plain arguments, and move any logic"
    " into a Python script or command of the project that the step runs"
)


class Step(TypedDict, total=False, extra_items=JsonValue):
    run: str
    shell: str


class RunDefaults(TypedDict, total=False, extra_items=JsonValue):
    shell: str


class Defaults(TypedDict, total=False, extra_items=JsonValue):
    run: RunDefaults


Job: Final = TypedDict(
    "Job",
    {
        "steps": Sequence[Step],
        "defaults": Defaults,
        "name": str,
        "uses": str,
        "if": str | bool,
    },
    total=False,
)


class Runs(TypedDict, total=False, extra_items=JsonValue):
    using: str
    steps: Sequence[Step]


class Trigger(TypedDict, total=False, extra_items=JsonValue):
    workflows: str | Sequence[str]


type Triggers = (
    str
    | Sequence[str]
    | Mapping[str, Trigger | Sequence[Mapping[str, str]] | None]
)


class StepFile(TypedDict, total=False, extra_items=JsonValue):
    name: str
    on: Triggers
    jobs: Mapping[str, Job]
    defaults: Defaults
    runs: Runs


STEP_FILE: Final[Schema[StepFile]] = Schema(name="StepFile", form="yaml")


@final
@record
class Located:
    place: str
    run: str | None
    shell: str | None


def shell_of(defaults: Defaults | None) -> str | None:
    run = defaults.get("run") if defaults else None
    return run.get("shell") if run else None


def default_of(place: str, *, defaults: Defaults | None) -> Located:
    return Located(place=place, run=None, shell=shell_of(defaults))


def steps_of(place: str, *, steps: Sequence[Step]) -> FrozenList[Located]:
    return FrozenList(
        Located(
            place=f"{place}step {number}",
            run=step.get("run"),
            shell=step.get("shell"),
        )
        for number, step in enumerate(steps, 1)
    )


def job_steps(name: str, *, job: Job) -> FrozenList[Located]:
    return FrozenList((
        default_of(
            f"the defaults of job `{name}`", defaults=job.get("defaults")
        ),
        *steps_of(f"job `{name}` ", steps=job.get("steps", ())),
    ))


def located(file: StepFile) -> FrozenList[Located]:
    runs = file.get("runs", Runs())
    using = runs.get("using")
    steps = runs.get("steps", ()) if using == COMPOSITE else ()
    return FrozenList((
        default_of("the defaults", defaults=file.get("defaults")),
        *steps_of("", steps=steps),
        *(
            found
            for name, job in file.get(
                "jobs", FrozenOrderedDict[str, Job]()
            ).items()
            for found in job_steps(name, job=job)
        ),
    ))


def words(line: str) -> FrozenList[str]:
    found = (match.group() for match in TOKEN.finditer(line))
    return FrozenList(takewhile(lambda token: not token.startswith("#"), found))


def operators(tokens: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        f"`{token}`"
        for token in tokens
        if OPERATOR.fullmatch(token) and token not in REDIRECTS
    )


def openings(tokens: Sequence[str]) -> FrozenList[str]:
    if not tokens:
        return FrozenList()
    first = next(iter(tokens))
    if first in KEYWORDS:
        return FrozenList((f"`{first}`",))
    if ASSIGNMENT.match(first):
        return FrozenList(("a variable assignment",))
    return FrozenList()


def expansions(tokens: Sequence[str]) -> FrozenList[str]:
    double = FrozenList(token for token in tokens if not token.startswith("'"))
    return FrozenList(
        name
        for name, found in (
            (
                "a command substitution",
                any(SUBSTITUTION.search(token) for token in double),
            ),
            (
                "a `${…}` expansion with an operator",
                any(OPERATED.search(token) for token in double),
            ),
        )
        if found
    )


def inline_code(tokens: Sequence[str]) -> FrozenList[str]:
    names = FrozenList(PurePosixPath(token).name for token in tokens)
    return FrozenList(
        f"inline `{name} {flag}` code"
        for position, name in enumerate(names)
        if INTERPRETER.fullmatch(name)
        for flag in tokens[position + 1 :]
        if flag in CODE_FLAGS
    )[:1]


def line_faults(line: str) -> FrozenList[str]:
    tokens = words(line)
    if QUOTES & FrozenOrderedSet(tokens):
        return FrozenList(("an unclosed quote",))
    return FrozenList((
        *openings(tokens),
        *operators(tokens),
        *expansions(tokens),
        *inline_code(tokens),
    ))


def script_faults(script: str) -> FrozenList[str]:
    expression = ("a `${{ }}` expression",) if EXPRESSION in script else ()
    joined = script.replace("\\\n", "")
    return FrozenList((
        *expression,
        *(fault for line in joined.splitlines() for fault in line_faults(line)),
    ))


def faults(step: Located) -> FrozenList[str]:
    shell = step.shell
    wrong = (f"`shell: {shell}`",) if shell not in {None, SHELL} else ()
    found = script_faults(step.run) if step.run else ()
    return FrozenList(FrozenOrderedSet((*wrong, *found)))


def reported(path: str, *, step: Located, found: Sequence[str]) -> str:
    return (
        f"{path}: {step.place} uses {', '.join(found)} [{RULE}]; {FIX}, or,"
        f" if it can't apply, a `{RULE}` exception with its reason"
    )


def findings(path: str, *, file: StepFile | Malformed) -> FrozenList[str]:
    if isinstance(file, Malformed):
        return FrozenList()
    return FrozenList(
        reported(path, step=step, found=found)
        for step in located(file)
        if (found := faults(step))
    )
