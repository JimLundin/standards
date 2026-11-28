import json
from dataclasses import dataclass
lazy from collections.abc import Iterator, Mapping, Sequence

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
    is_list,
    parse_json,
    strings,
    table,
)

CONFIGS = FrozenList(("knip.json", "knip.jsonc"))
CACHE = "node_modules/.cache/standards"
WRITTEN = FrozenOrderedDict({
    "production": f"{CACHE}/knip.json",
    "tests": f"{CACHE}/knip-tests.json",
})
ENTRY = "entry"
WORKSPACES = "workspaces"
DECLARED = FrozenList(("$schema", ENTRY, WORKSPACES))
WILDCARDS = "*?[{("
PRODUCTION = "!"
REMOVE = "remove it"


@dataclass(frozen=True, slots=True)
class Config:
    path: str
    fields: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Refusal:
    where: str
    pattern: str
    problem: str
    fix: str


def config_of(texts: Mapping[str, str]) -> Config:
    path = next((path for path in CONFIGS if path in texts), CONFIGS[0])
    return Config(path, parse_json(texts.get(path)))


def patterns(value: object) -> FrozenList[str]:
    if isinstance(value, str):
        return FrozenList((value,))
    return strings(value)


def shown(value: object) -> FrozenList[str]:
    if isinstance(value, str):
        return FrozenList((value,))
    if is_list(value):
        return FrozenList(
            item if isinstance(item, str) else json.dumps(item)
            for item in value
        )
    return FrozenList((json.dumps(value),))


def problem(key: str, pattern: str) -> tuple[str, str] | None:
    if pattern.startswith("!"):
        return "negates", REMOVE
    if key != ENTRY:
        return "sets", REMOVE
    if any(char in pattern for char in WILDCARDS):
        return "has the wildcard", REMOVE
    if not pattern.endswith(PRODUCTION):
        return f"lacks `{PRODUCTION}` on", f"end it in `{PRODUCTION}`"
    return None


def scope_refusals(
    where: str, scope: Mapping[str, object], declared: Sequence[str]
) -> Iterator[Refusal]:
    for key, value in scope.items():
        if key == WORKSPACES and key in declared:
            for name, workspace in table(value).items():
                yield from scope_refusals(
                    f"{where}{key}.{name}.", table(workspace), (ENTRY,)
                )
        elif key not in declared or key == ENTRY:
            yield from (
                Refusal(f"{where}{key}", pattern, *found)
                for pattern in shown(value)
                if (found := problem(key, pattern))
            )


def refusals(config: Mapping[str, object]) -> FrozenList[Refusal]:
    return FrozenList(scope_refusals("", config, DECLARED))


def excepted(exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        entry.path
        for entry in exceptions.entries
        if rule_covers(entry.rule, UNUSED) and not entry.names
    )


def tests_config(
    config: Mapping[str, object], exceptions: Exceptions
) -> Mapping[str, object]:
    return {
        **config,
        "ignore": [*patterns(config.get("ignore")), *excepted(exceptions)],
    }


def production_config(
    config: Mapping[str, object], exceptions: Exceptions
) -> Mapping[str, object]:
    return {
        **tests_config(config, exceptions),
        "includeEntryExports": True,
        "ignoreFiles": [
            *patterns(config.get("ignoreFiles")),
            *tests_of("typescript"),
        ],
    }


CONFIGURED = FrozenOrderedDict({
    "production": production_config,
    "tests": tests_config,
})


def request(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((*CONFIGS, EXCEPTIONS)))


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    written = WRITTEN[arguments[0]]
    config = CONFIGURED[arguments[0]](
        config_of(inputs.texts).fields, exceptions_in(inputs)
    )
    return Outcome(
        FrozenList((written,)),
        writes=FrozenOrderedDict({written: json.dumps(config)}),
    )
