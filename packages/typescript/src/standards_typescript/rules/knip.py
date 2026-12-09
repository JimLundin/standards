from collections.abc import Mapping, Sequence
from dataclasses import replace
from fnmatch import fnmatchcase
from json import dumps
from pathlib import PurePosixPath
from typing import (
    Final,
    Literal,
    NotRequired,
    Protocol,
    TypedDict,
    assert_never,
    final,
)
lazy from collections.abc import Iterator

from checks.base.exceptions import (
    EXCEPTIONS,
    UNUSED,
    Exceptions,
    Issue,
    named,
    rule_covers,
)
from checks.base.package_json import (
    MANIFEST,
    PACKAGE_MANIFEST,
    PackageManifest,
    load_package_json,
)
from checks.base.schema import (
    JSON_TABLE,
    JSONC_TABLE,
    JsonValue,
    Malformed,
    Records,
    Schema,
    Wanted,
    accepted,
    recorded,
    sought,
    valid,
)
from checks.base.sides import tests_of
from checks.base.stale import reported
from checks.base.values import Outcome, matches
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from standards_typescript.rules.config_data import json_table

CONFIGS: Final = FrozenList(("knip.json", "knip.jsonc"))
FILES: Final = FrozenList((*CONFIGS, MANIFEST))
ROOT: Final = "."
CACHE: Final = "node_modules/.cache/standards"
type KnipMode = Literal["production", "tests"]
ENTRY: Final = "entry"
WORKSPACES: Final = "workspaces"
DECLARED: Final = FrozenList(("$schema", ENTRY, WORKSPACES))
WILDCARDS: Final = "*?[{("
PRODUCTION: Final = "!"
REMOVE: Final = "remove it"
IGNORED: Final = FrozenList(("ignoreBinaries", "ignoreDependencies"))


@final
@record
class Refusal:
    where: str
    pattern: str
    problem: str
    fix: str


class WorkspaceFields(TypedDict, total=False, extra_items=JsonValue):
    entry: str | Sequence[str]


KnipFields: Final = TypedDict(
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


@final
@record
class Config:
    path: str
    table: Mapping[str, JsonValue]
    fields: KnipFields


KNIP_FIELDS: Final[Schema[KnipFields]] = Schema(name="KnipFields", form="data")


def written_as(path: str) -> Schema[dict[str, JsonValue]]:
    return JSONC_TABLE if path.endswith(".jsonc") else JSON_TABLE


def config_wanted(
    texts: Mapping[str, str], *, records: Records
) -> FrozenList[Wanted]:
    match configured_text(texts):
        case None:
            return FrozenList()
        case path, source:
            return table_wanted(
                Wanted(schema=written_as(path), text=source), records=records
            )


def table_wanted(table: Wanted, *, records: Records) -> FrozenList[Wanted]:
    raw = records.get(table)
    if raw is None or isinstance(raw, Malformed):
        return FrozenList((table,))
    return FrozenList((table, Wanted(schema=KNIP_FIELDS, text=dumps(raw))))


def wanted(texts: Mapping[str, str], *, records: Records) -> FrozenList[Wanted]:
    return config_wanted(texts, records=records) + sought(
        PACKAGE_MANIFEST, texts.get(MANIFEST)
    )


def configured_text(texts: Mapping[str, str]) -> tuple[str, str] | None:
    return next(
        (
            (path, source)
            for path in CONFIGS
            if (source := texts.get(path)) is not None
        ),
        None,
    )


def config_of(texts: Mapping[str, str], *, records: Records) -> Config:
    match configured_text(texts):
        case None:
            return Config(
                path=next(iter(CONFIGS)),
                table=FrozenOrderedDict[str, JsonValue](),
                fields=KnipFields(),
            )
        case path, source:
            return config_at(path, source=source, records=records)


def config_at(path: str, *, source: str, records: Records) -> Config:
    raw = accepted(records, schema=written_as(path), source=source, origin=path)
    return Config(
        path=path,
        table=raw,
        fields=accepted(
            records, schema=KNIP_FIELDS, source=dumps(raw), origin=path
        ),
    )


def patterns(value: str | Sequence[str]) -> FrozenList[str]:
    return FrozenList((value,) if isinstance(value, str) else value)


def shown(value: JsonValue) -> FrozenList[str]:
    match value:
        case str():
            return FrozenList((value,))
        case list():
            return FrozenList(
                item if isinstance(item, str) else dumps(item) for item in value
            )
        case _:
            return FrozenList((dumps(value),))


def problem(
    key: str, *, pattern: str, named: str, files: Sequence[str]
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
    where: str, *, workspaces: JsonValue, files: Sequence[str]
) -> Iterator[Refusal]:
    for name, workspace in json_table(workspaces).items():
        yield from scope_refusals(
            f"{where}.{name}.",
            scope=json_table(workspace),
            declared=(ENTRY,),
            named=name,
            files=files,
        )


def scope_refusals(
    where: str,
    *,
    scope: Mapping[str, JsonValue],
    declared: Sequence[str],
    named: str,
    files: Sequence[str],
) -> Iterator[Refusal]:
    for key, value in scope.items():
        if key == WORKSPACES and key in declared:
            yield from workspace_refusals(
                f"{where}{key}", workspaces=value, files=files
            )
        elif key not in declared or key == ENTRY:
            yield from (
                Refusal(
                    where=f"{where}{key}",
                    pattern=pattern,
                    problem=described,
                    fix=fix,
                )
                for pattern in shown(value)
                if (
                    found := problem(
                        key, pattern=pattern, named=named, files=files
                    )
                )
                for described, fix in (found,)
            )


def refusals(
    config: Mapping[str, JsonValue], *, files: Sequence[str]
) -> FrozenList[Refusal]:
    return FrozenList(
        scope_refusals(
            "", scope=config, declared=DECLARED, named=ROOT, files=files
        )
    )


def excepted(exceptions: Exceptions) -> FrozenList[str]:
    return FrozenList(
        entry.path
        for entry in exceptions.entries
        if rule_covers(entry.rule, found=UNUSED) and not entry.names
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
    workspaces: Mapping[str, JsonValue], *, workspace: str
) -> Mapping[str, JsonValue]:
    if workspace in workspaces:
        return json_table(workspaces.get(workspace))
    keys = sorted(
        (key for key in workspaces if matches(workspace, glob=key)), key=depth
    )
    return next(
        (json_table(workspaces.get(key)) for key in reversed(keys)),
        FrozenOrderedDict[str, JsonValue](),
    )


def with_names(
    workspaces: Mapping[str, JsonValue], *, items: Mapping[str, Sequence[str]]
) -> Mapping[str, JsonValue]:
    return {
        **workspaces,
        **{
            workspace: {
                **covering(workspaces, workspace=workspace),
                **{key: [*names] for key in IGNORED},
            }
            for workspace, names in items.items()
        },
    }


def ignored(
    config: Config, *, exceptions: Exceptions
) -> Mapping[str, JsonValue]:
    return {
        **config.table,
        "ignore": [
            *patterns(config.fields.get("ignore", ())),
            *excepted(exceptions),
        ],
    }


def tests_config(
    texts: Mapping[str, str], *, exceptions: Exceptions, records: Records
) -> Mapping[str, JsonValue]:
    config = ignored(config_of(texts, records=records), exceptions=exceptions)
    items = named_items(exceptions)
    if not items:
        return config
    if WORKSPACES in config:
        return {
            **config,
            WORKSPACES: with_names(
                json_table(config.get(WORKSPACES)), items=items
            ),
        }
    root = {ENTRY: config.get(ENTRY)} if ENTRY in config else {}
    return {
        **{key: value for key, value in config.items() if key != ENTRY},
        WORKSPACES: with_names({ROOT: root}, items=items),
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
    config: KnipFields, *, manifest: PackageManifest
) -> Mapping[str, JsonValue]:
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
    texts: Mapping[str, str], *, exceptions: Exceptions, records: Records
) -> Mapping[str, JsonValue]:
    config = config_of(texts, records=records)
    return {
        **{
            key: value
            for key, value in ignored(config, exceptions=exceptions).items()
            if key != ENTRY
        },
        WORKSPACES: with_names(
            declared_entries(
                config.fields,
                manifest=load_package_json(
                    recorded(
                        records,
                        schema=PACKAGE_MANIFEST,
                        source=texts.get(MANIFEST),
                    )
                ),
            ),
            items=named_items(exceptions),
        ),
        "includeEntryExports": True,
        "ignoreFiles": [
            *patterns(config.fields.get("ignoreFiles", ())),
            *tests_of("typescript"),
        ],
    }


class Configure(Protocol):
    @staticmethod
    def __call__(
        texts: Mapping[str, str], /, *, exceptions: Exceptions, records: Records
    ) -> Mapping[str, JsonValue]: ...


def written_path(mode: KnipMode, *, audit: bool) -> str:
    suffix = "-audit" if audit else ""
    match mode:
        case "production":
            return f"{CACHE}/knip{suffix}.json"
        case "tests":
            return f"{CACHE}/knip-tests{suffix}.json"
        case _:
            assert_never(mode)


def configure(mode: KnipMode) -> Configure:
    match mode:
        case "production":
            return production_config
        case "tests":
            return tests_config
        case _:
            assert_never(mode)


def with_fallback_stryker(
    config: Mapping[str, JsonValue], *, path: str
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


@final
@record
class KnipSetup:
    mode: KnipMode
    fallback: str | None = None
    audit: bool = False


def run(
    setup: KnipSetup,
    *,
    texts: Mapping[str, str],
    exceptions: Exceptions,
    records: Records,
) -> Outcome:
    audit = setup.audit
    written = written_path(setup.mode, audit=audit)
    configured = configure(setup.mode)(
        texts,
        exceptions=(
            replace(exceptions, entries=FrozenList()) if audit else exceptions
        ),
        records=records,
    )
    config = (
        with_fallback_stryker(configured, path=setup.fallback)
        if setup.fallback is not None
        else configured
    )
    return Outcome(
        lines=FrozenList((written,)),
        writes=FrozenOrderedDict({written: dumps(config)}),
    )


class KnipHint(TypedDict, extra_items=JsonValue):
    type: str
    identifier: str
    workspace: NotRequired[str]


@final
@record
class IgnoredHint:
    name: str
    workspace: str
    kind: str


def ignored_hints(
    hints: Sequence[KnipHint] | Malformed,
) -> FrozenList[IgnoredHint]:
    return FrozenList(
        IgnoredHint(
            name=hint.get("identifier"),
            workspace=hint.get("workspace") or ROOT,
            kind=hint.get("type"),
        )
        for hint in valid(hints)
        if hint.get("type") in IGNORED
    )


def stale(
    hints: Sequence[KnipHint] | Malformed, *, exceptions: Exceptions
) -> Outcome:
    found = ignored_hints(hints)
    paths = manifests(exceptions)
    issues = FrozenList(
        Issue(
            path=f"{EXCEPTIONS} ({paths.get(workspace, workspace)})",
            message=f"unused name `{name}` matches no finding; fix: remove it from `names`",
            entry=paths.get(workspace, workspace),
        )
        for name, workspace in dict.fromkeys(
            (hint.name, hint.workspace) for hint in found
        )
        if all(
            IgnoredHint(name=name, workspace=workspace, kind=key) in found
            for key in IGNORED
        )
    )
    return reported((), stale=issues) if issues else Outcome()
