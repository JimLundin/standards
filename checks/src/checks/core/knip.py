import json
from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence

from ordered import FrozenList, FrozenOrderedDict

from checks.core.exceptions import (
    EXCEPTIONS,
    UNUSED,
    Exceptions,
    exceptions_in,
    rule_covers,
)
from checks.core.sides import tests_of
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    parse_json,
    strings,
    table,
)

CONFIGS = FrozenList(("knip.json", "knip.jsonc"))
WRITTEN = "node_modules/.cache/standards/knip.json"
PATTERNS = FrozenList(("entry", "project", "ignore", "ignoreFiles"))
WILDCARDS = "*?[{("


@dataclass(frozen=True, slots=True)
class Config:
    path: str
    fields: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Refusal:
    where: str
    pattern: str
    problem: str


def config_of(texts: Mapping[str, str]) -> Config:
    path = next((path for path in CONFIGS if path in texts), CONFIGS[0])
    return Config(path, parse_json(texts.get(path)))


def patterns(value: object) -> FrozenList[str]:
    if isinstance(value, str):
        return FrozenList((value,))
    return strings(value)


def problem(key: str, pattern: str) -> str | None:
    if pattern.startswith("!"):
        return "negates"
    if key == "project":
        return "sets"
    if key == "entry" and any(char in pattern for char in WILDCARDS):
        return "has the wildcard"
    return None


def refusals(config: Mapping[str, object]) -> FrozenList[Refusal]:
    places = (
        ("", config),
        *(
            (f"workspaces.{name}.", table(scope))
            for name, scope in table(config.get("workspaces")).items()
        ),
    )
    return FrozenList(
        Refusal(f"{where}{key}", pattern, found)
        for where, scope in places
        for key in PATTERNS
        for pattern in patterns(scope.get(key))
        if (found := problem(key, pattern))
    )


def production_config(
    config: Mapping[str, object], exceptions: Exceptions
) -> Mapping[str, object]:
    excepted = FrozenList(
        entry.path
        for entry in exceptions.entries
        if rule_covers(entry.rule, UNUSED) and not entry.names
    )
    return {
        **config,
        "ignore": [*patterns(config.get("ignore")), *excepted],
        "ignoreFiles": [
            *patterns(config.get("ignoreFiles")),
            *tests_of("typescript"),
        ],
    }


def request(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((*CONFIGS, EXCEPTIONS)))


def run(_: Sequence[str], inputs: Inputs) -> Outcome:
    config = production_config(
        config_of(inputs.texts).fields, exceptions_in(inputs)
    )
    return Outcome(
        FrozenList((WRITTEN,)),
        writes=FrozenOrderedDict({WRITTEN: json.dumps(config)}),
    )
