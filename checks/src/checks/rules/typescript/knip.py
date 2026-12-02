import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import TypedDict, cast
lazy from collections.abc import Iterator

from ordered import FrozenList, FrozenOrderedDict

from checks.base.decoding import (
    DecodeError,
    JsonValue,
    decode_json,
    decode_jsonc,
    validate,
)
from checks.base.exceptions import (
    EXCEPTIONS,
    UNUSED,
    Exceptions,
    exceptions_in,
    named,
    rule_covers,
)
from checks.base.package_json import (
    MANIFEST,
    PackageManifest,
    load_package_json,
)
from checks.base.sides import tests_of
from checks.base.values import (
    Inputs,
    Outcome,
    Request,
    listing,
    matches,
    operands,
    required,
)
from checks.rules.typescript.config_data import json_table

CONFIGS = FrozenList(("knip.json", "knip.jsonc"))
ROOT = "."
CACHE = "node_modules/.cache/standards"
WRITTEN = FrozenOrderedDict({
    "production": f"{CACHE}/knip.json",
    "tests": f"{CACHE}/knip-tests.json",
    "production-audit": f"{CACHE}/knip-audit.json",
    "tests-audit": f"{CACHE}/knip-tests-audit.json",
})
ENTRY = "entry"
WORKSPACES = "workspaces"
DECLARED = FrozenList(("$schema", ENTRY, WORKSPACES))
WILDCARDS = "*?[{("
PRODUCTION = "!"
REMOVE = "remove it"
IGNORED = FrozenList(("ignoreBinaries", "ignoreDependencies"))
IGNORED_KEYS = "|".join(IGNORED)
UNUSED_IGNORE = re.compile(
    rf"^(\S+) +Remove from \S+(?: → (.+?))? → ({IGNORED_KEYS}) *$"
)
ROOT_HINT = "(root)"


@dataclass(frozen=True, slots=True)
class Refusal:
    where: str
    pattern: str
    problem: str
    fix: str


class WorkspaceFields(TypedDict, total=False, extra_items=JsonValue):
    entry: str | Sequence[str]


KnipFields = TypedDict(
    "KnipFields",
    {
        "$schema": str,
        "entry": str | Sequence[str],
        "workspaces": Mapping[str, WorkspaceFields],
        "ignore": str | Sequence[str],
        "ignoreFiles": str | Sequence[str],
    },
    total=False,
    extra_items=JsonValue,
)


@dataclass(frozen=True, slots=True)
class Config:
    path: str
    fields: KnipFields


def validated_fields(source: Mapping[str, JsonValue]) -> KnipFields:
    _ = validate(source, KnipFields)
    return cast("KnipFields", source)


def config_of(texts: Mapping[str, str]) -> Config:
    path = next((path for path in CONFIGS if path in texts), None)
    if path is None:
        return Config(next(iter(CONFIGS)), KnipFields())
    source = required(texts, path)
    decode = decode_jsonc if path.endswith(".jsonc") else decode_json
    try:
        raw = decode(source, dict[str, JsonValue])
        fields = validated_fields(raw)
    except DecodeError as error:
        detail = f"{path}: {error}"
        raise DecodeError(detail) from None
    return Config(path, fields)


def patterns(value: str | Sequence[str]) -> FrozenList[str]:
    return FrozenList((value,) if isinstance(value, str) else value)


def shown(value: JsonValue) -> FrozenList[str]:
    match value:
        case str():
            return FrozenList((value,))
        case list():
            return FrozenList(
                item if isinstance(item, str) else json.dumps(item)
                for item in value
            )
        case _:
            return FrozenList((json.dumps(value),))


def problem(
    key: str, pattern: str, named: str, files: Sequence[str]
) -> tuple[str, str] | None:
    if pattern.startswith("!"):
        return "negates", REMOVE
    if key != ENTRY:
        return "sets", REMOVE
    if any(char in pattern for char in WILDCARDS):
        return "has the wildcard", REMOVE
    if not pattern.endswith(PRODUCTION):
        return f"lacks `{PRODUCTION}` on", f"end it in `{PRODUCTION}`"
    path = f"{named}/{pattern.removeprefix('./').removesuffix(PRODUCTION)}"
    if not any(fnmatchcase(file, path.removeprefix("./")) for file in files):
        return "names the unlisted file", "name a file git lists, or remove it"
    return None


def workspace_refusals(
    where: str, workspaces: JsonValue, files: Sequence[str]
) -> Iterator[Refusal]:
    for name, workspace in json_table(workspaces).items():
        yield from scope_refusals(
            f"{where}.{name}.", json_table(workspace), (ENTRY,), name, files
        )


def scope_refusals(
    where: str,
    scope: Mapping[str, JsonValue],
    declared: Sequence[str],
    named: str,
    files: Sequence[str],
) -> Iterator[Refusal]:
    for key, value in scope.items():
        if key == WORKSPACES and key in declared:
            yield from workspace_refusals(f"{where}{key}", value, files)
        elif key not in declared or key == ENTRY:
            yield from (
                Refusal(f"{where}{key}", pattern, *found)
                for pattern in shown(value)
                if (found := problem(key, pattern, named, files))
            )


def refusals(
    config: Mapping[str, JsonValue], files: Sequence[str]
) -> FrozenList[Refusal]:
    return FrozenList(scope_refusals("", config, DECLARED, ROOT, files))


def excepted(exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        entry.path
        for entry in exceptions.entries
        if rule_covers(entry.rule, UNUSED) and not entry.names
    )


def workspace_of(path: str) -> str:
    return str(PurePosixPath(path).parent)


def manifests(exceptions: Exceptions) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (workspace_of(entry.path), entry.path)
        for entry in named(exceptions.entries)
        if PurePosixPath(entry.path).name == MANIFEST
    )


def named_items(
    exceptions: Exceptions,
) -> FrozenOrderedDict[str, FrozenList[str]]:
    return FrozenOrderedDict(
        (
            workspace,
            FrozenList(
                dict.fromkeys(
                    name
                    for entry in named(exceptions.entries)
                    if workspace_of(entry.path) == workspace
                    for name in entry.names
                )
            ),
        )
        for workspace in manifests(exceptions)
    )


def depth(pattern: str) -> int:
    return len(pattern.split("/"))


def covering(
    workspaces: Mapping[str, JsonValue], workspace: str
) -> Mapping[str, JsonValue]:
    if workspace in workspaces:
        return json_table(workspaces.get(workspace))
    keys = sorted(
        (key for key in workspaces if matches(workspace, key)), key=depth
    )
    best = next(reversed(keys), None)
    return json_table(workspaces.get(best)) if best is not None else {}


def with_names(
    workspaces: Mapping[str, JsonValue], items: Mapping[str, Sequence[str]]
) -> dict[str, JsonValue]:
    return {
        **workspaces,
        **{
            workspace: {
                **covering(workspaces, workspace),
                **{key: [*names] for key in IGNORED},
            }
            for workspace, names in items.items()
        },
    }


def ignored(config: Config, exceptions: Exceptions) -> Mapping[str, JsonValue]:
    return {
        **config.fields,
        "ignore": [
            *patterns(config.fields.get("ignore", ())),
            *excepted(exceptions),
        ],
    }


def tests_config(inputs: Inputs, *, audit: bool) -> Mapping[str, JsonValue]:
    exceptions = (
        Exceptions(FrozenList(), FrozenList())
        if audit
        else exceptions_in(inputs)
    )
    config = ignored(config_of(inputs.texts), exceptions)
    items = named_items(exceptions)
    if not items:
        return config
    if WORKSPACES in config:
        return {
            **config,
            WORKSPACES: with_names(json_table(config.get(WORKSPACES)), items),
        }
    root = {ENTRY: config.get(ENTRY)} if ENTRY in config else {}
    return {
        **{key: value for key, value in config.items() if key != ENTRY},
        WORKSPACES: with_names({ROOT: root}, items),
    }


def listed(manifest: PackageManifest) -> FrozenList[str]:
    value = manifest.get("workspaces", ())
    packages = value.get("packages", ()) if isinstance(value, dict) else value
    return FrozenList(
        pattern.removeprefix("./")
        for pattern in packages
        if not pattern.startswith("!")
    )


def declared_entries(
    config: KnipFields, manifest: PackageManifest
) -> dict[str, JsonValue]:
    workspaces = config.get("workspaces", {})
    root = workspaces.get(ROOT, {})
    return {
        **{pattern: {ENTRY: []} for pattern in listed(manifest)},
        **{
            name: {ENTRY: [*patterns(workspace.get("entry", ()))]}
            for name, workspace in workspaces.items()
        },
        ROOT: {
            ENTRY: [
                *patterns(config.get("entry", ())),
                *patterns(root.get("entry", ())),
            ]
        },
    }


def production_config(
    inputs: Inputs, *, audit: bool
) -> Mapping[str, JsonValue]:
    config = config_of(inputs.texts)
    exceptions = (
        Exceptions(FrozenList(), FrozenList())
        if audit
        else exceptions_in(inputs)
    )
    return {
        **{
            key: value
            for key, value in ignored(config, exceptions).items()
            if key != ENTRY
        },
        WORKSPACES: with_names(
            declared_entries(
                config.fields, load_package_json(inputs.texts.get(MANIFEST))
            ),
            named_items(exceptions),
        ),
        "includeEntryExports": True,
        "ignoreFiles": [
            *patterns(config.fields.get("ignoreFiles", ())),
            *tests_of("typescript"),
        ],
    }


CONFIGURED = FrozenOrderedDict({
    "production": production_config,
    "tests": tests_config,
})


def request(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((*CONFIGS, MANIFEST, EXCEPTIONS)))


def with_fallback_stryker(
    config: Mapping[str, JsonValue], path: str
) -> Mapping[str, JsonValue]:
    plugin: JsonValue = {"config": [path]}
    if WORKSPACES not in config:
        return {**config, "stryker": plugin}
    workspaces = json_table(config.get(WORKSPACES))
    root = json_table(workspaces.get(ROOT))
    return {
        **config,
        WORKSPACES: {**workspaces, ROOT: {**root, "stryker": plugin}},
    }


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    mode, *paths = operands(arguments)
    audit = "--audit" in arguments
    written = required(WRITTEN, f"{mode}-audit" if audit else mode)
    config = required(CONFIGURED, mode)(inputs, audit=audit)
    if (fallback := next(iter(paths), None)) is not None:
        config = with_fallback_stryker(config, fallback)
    return Outcome(
        FrozenList((written,)),
        writes=FrozenOrderedDict({written: json.dumps(config)}),
    )


def stale_request(_: Sequence[str], _inputs: Inputs) -> Request:
    return Request(FrozenList((EXCEPTIONS,)), stdin=True)


def stale(_: Sequence[str], inputs: Inputs) -> Outcome:
    hints = FrozenList(
        (
            found.group(1),
            ROOT if found.group(2) in {None, ROOT_HINT} else found.group(2),
            found.group(3),
        )
        for line in inputs.stdin.splitlines()
        if (found := UNUSED_IGNORE.match(line))
    )
    paths = manifests(exceptions_in(inputs))
    return listing(
        FrozenList(
            (
                f"{EXCEPTIONS} ({paths.get(workspace, workspace)}): unused"
                f" name `{name}` matches no finding; fix: remove it from"
                " `names`"
            )
            for name, workspace in dict.fromkeys(
                (name, workspace) for name, workspace, _ in hints
            )
            if all((name, workspace, key) in hints for key in IGNORED)
        )
    )
