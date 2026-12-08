import hashlib
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import partial, wraps
from pathlib import Path
lazy from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base import ast_grep, comments
from checks.base.exceptions import (
    EXCEPTIONS,
    SLOP,
    ExceptionDocument,
    Exceptions,
    load,
)
from checks.base.git_index import File, project, project_ignored, records
from checks.base.schema import InvalidInputError
from checks.base.sides import LANGUAGES, language_of
from checks.base.values import (
    Outcome,
    Verdict,
    required,
    stamped_status,
    summarized,
)
from checks.plan.declaration import Command, Unit
from checks.plan.parts import PartDocument
from checks.plan.parts import load as load_parts
from checks.plan.suites import SUITES
from checks.plan.tools import Tool
from checks.plan.verdicts import (
    FAILED,
    StoppedError,
    ensured,
    settled,
    started,
    succeeded,
)
from checks.rules.docs import doc_links, glossary, placement
from checks.rules.docs.doc_links import scope_of
from checks.rules.repository import (
    part_coverage,
    policy,
    script_mode,
    workflows,
)
from checks.rules.repository.part_coverage import Gated
from checks.rules.repository.policy import Policy
from checks.rules.repository.script_mode import Modes
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.git import (
    blob_name,
    scripts,
    shebangs,
    tracks_modes,
    worktree,
)
from checks.runtime.process import captured
from checks.runtime.runner import log_of
from checks.runtime.schemas import KINDS, known, staged
lazy from checks.base.comments import Source
lazy from checks.base.exceptions import Issue
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context, Fingerprint, Step
lazy from checks.rules.docs.doc_links import Scope
lazy from checks.rules.repository.drift import Configuration
lazy from checks.rules.repository.drift import Snapshot as Configured
lazy from checks.runtime.schemas import Kinds

type Judge = Callable[[], Outcome]

SCC = Tool(
    "SCC",
    FrozenList(("scc", "--version")),
    "go install github.com/boyter/scc/v4@v{}",
    tier="release",
)
WORKFLOWS = FrozenList((".github/workflows/*.yml", ".github/workflows/*.yaml"))
ACTIONS = FrozenList((
    "action.yml",
    "action.yaml",
    ".github/actions/*/action.yml",
    ".github/actions/*/action.yaml",
))
STEP_FILES = WORKFLOWS + ACTIONS
NO_WORKFLOWS = Verdict("skipped", "no workflows in .github/workflows")
NO_WORKTREE = Verdict("skipped", "no Git worktree")
NO_UVX = Verdict("skipped", "uvx not installed", "install uvx")
FETCHED = FrozenOrderedDict({
    "actionlint": "ACTIONLINT",
    "shellcheck": "SHELLCHECK",
})
ERRORS_AS_JSON = "{{range $err := .}}{{json $err}}\\n{{end}}"
CHANGED = "measurement inputs changed since the check began"
RERUN = "rerun the check"
MEASURED = Verdict("failed", CHANGED, RERUN)
UNCOUNTED = ".git,mutants,mutants.out,mutants.out.old,.stryker-tmp"


def matching(paths: Iterable[str], globs: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        path for path in paths if any(fnmatchcase(path, glob) for glob in globs)
    )


def listed(taken: Snapshot | None, globs: Sequence[str]) -> FrozenList[str]:
    if taken is None:
        return FrozenList()
    return matching((entry.path for entry in project(taken)), globs)


def read(root: str, path: str) -> str | None:
    found = Path(root, path)
    if not found.is_file():
        return None
    try:
        return found.read_bytes().decode().replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        message = f"{path} is not UTF-8: {error.reason} at byte {error.start}"
        raise InvalidInputError(message) from None


def texts(root: str, paths: Iterable[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, text)
        for path in FrozenOrderedSet(paths)
        if (text := read(root, path)) is not None
    )


def exceptions_at(root: str) -> Exceptions:
    return load(
        optional(decode_toml, read(root, EXCEPTIONS), ExceptionDocument)
    )


def told(context: Context, check: str, outcome: Outcome) -> Verdict:
    with Path(log_of(context, check)).open("ab") as log:
        _ = log.write("".join(f"{line}\n" for line in outcome.lines).encode())
    return Verdict(
        "passed" if outcome.status == 0 else "failed", findings=outcome.findings
    )


def undecoded(
    context: Context, check: str, error: InvalidInputError
) -> Verdict:
    return told(
        context, check, Outcome(FrozenList((f"{check}: {error}",)), status=1)
    )


def applied(context: Context, check: str, judge: Judge) -> Outcome | Verdict:
    try:
        outcome = judge()
    except InvalidInputError as error:
        return undecoded(context, check, error)
    for path, text in outcome.writes.items():
        target = Path(context.project, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_bytes(text.encode())
    return outcome


def stopping[**P, T](step: Callable[P, T]) -> Callable[P, T | Verdict]:
    @wraps(step)
    def run(*args: P.args, **kwargs: P.kwargs) -> T | Verdict:
        try:
            return step(*args, **kwargs)
        except StoppedError as stop:
            return stop.verdict

    return run


def accepted(context: Context, check: str, judge: Judge) -> Outcome:
    found = settled(applied(context, check, judge))
    if found.status:
        raise StoppedError(told(context, check, found))
    return found


def ruled(context: Context, check: str, judge: Judge) -> Verdict:
    found = applied(context, check, judge)
    if isinstance(found, Verdict):
        return found
    return told(context, check, found)


def no_source_issues(
    _snapshot: Configured, _sources: Mapping[str, Source]
) -> Iterator[Issue]:
    yield from ()


@dataclass(frozen=True, slots=True)
class Standard:
    configuration: Configuration
    drift: Callable[[Configured], Iterator[Issue]]
    wanted: Callable[[Configured], FrozenList[Wanted]]
    sourced: Callable[[Configured, Mapping[str, Source]], Iterator[Issue]] = (
        no_source_issues
    )


def standard_wanted(
    asked: Policy, standard: Standard, found: Mapping[str, str], held: Records
) -> FrozenList[Wanted]:
    snapshot = policy.snapshot_of(asked, found, held)
    return policy.wanted(asked, found, held, standard.wanted(snapshot))


def standard_run(
    asked: Policy, standard: Standard, found: Mapping[str, str], held: Records
) -> Outcome:
    snapshot = policy.snapshot_of(asked, found, held)
    drifted = FrozenList(standard.drift(snapshot))
    parsed = comments.sources(asked.language, snapshot.project)
    sourced = FrozenList(standard.sourced(snapshot, parsed))
    judged = policy.Judged(drifted, parsed, sourced)
    return policy.run(asked, found, held, judged)


def policy_judged(
    asked: Policy, standard: Standard, kinds: Kinds, found: Mapping[str, str]
) -> Outcome:
    held = staged(kinds, partial(standard_wanted, asked, standard, found))
    return standard_run(asked, standard, found, held)


def policy_outcome(
    root: str, asked: Policy, standard: Standard, kinds: Kinds
) -> Outcome:
    found = texts(root, policy.paths(asked, exceptions_at(root)))
    return policy_judged(asked, standard, kinds, found)


def checked_policy(
    context: Context,
    standard: Standard,
    kinds: Kinds,
    paths: Sequence[str],
    resolved: FrozenOrderedDict[str, str] | None = None,
) -> Verdict:
    taken = context.snapshot
    asked = Policy(
        standard.configuration,
        Path(context.standards).as_posix(),
        FrozenList(paths),
        resolved or FrozenOrderedDict(),
        project_ignored(taken) if taken else FrozenList(),
    )
    return ruled(
        context,
        "exceptions",
        partial(policy_outcome, context.project, asked, standard, kinds),
    )


def policed(
    standard: Standard, kinds: Kinds, context: Context, _: Sequence[str]
) -> Verdict:
    paths = listed(context.snapshot, ("*",))
    return checked_policy(context, standard, kinds, paths)


def fetch(context: Context, name: str) -> None:
    pin = required(context.pins, required(FETCHED, name))
    status = captured(
        ("uvx", "-q", "--from", f"{name}-py=={pin}", name, "--version"),
        context.project,
        str(Path(context.logs, f"{name}.version")),
        log_of(context, "workflows"),
    )
    source = f"https://pypi.org/project/{name}-py/{pin}/"
    unfetched = Verdict("failed", f"{name} {pin} not fetched from {source}")
    succeeded(started(status, NO_UVX), unfetched)


def linted(context: Context, paths: Sequence[str]) -> str:
    for name in FETCHED:
        fetch(context, name)
    config = Path(context.logs, "actionlint.yaml")
    errors = Path(context.logs, "actionlint.jsonl")
    _ = config.write_bytes(b"")
    status = captured(
        (
            "uvx",
            "-q",
            "--from",
            f"actionlint-py=={required(context.pins, 'ACTIONLINT')}",
            "--with",
            f"shellcheck-py=={required(context.pins, 'SHELLCHECK')}",
            "actionlint",
            "-config-file",
            config.as_posix(),
            "-shellcheck=shellcheck",
            "-pyflakes=",
            "-format",
            ERRORS_AS_JSON,
            *paths,
        ),
        context.project,
        str(errors),
        log_of(context, "workflows"),
    )
    found = errors.read_bytes().decode()
    ensured(FAILED, condition=not workflows.actionlint_failed(status, found))
    return found


@stopping
def actionlint(context: Context, _packages: Sequence[str]) -> Verdict:
    paths = listed(context.snapshot, WORKFLOWS)
    found = linted(context, paths) if paths else ""
    files = texts(context.project, listed(context.snapshot, STEP_FILES))
    return ruled(
        context,
        "workflows",
        lambda: workflows.run(
            found,
            files,
            exceptions_at(context.project),
            known(KINDS, workflows.wanted(found, files)),
        ),
    )


def workflow(context: Context) -> Unit:
    return Unit(
        "workflows",
        "commit",
        "project",
        actionlint if listed(context.snapshot, STEP_FILES) else NO_WORKFLOWS,
        tools=FrozenList(FETCHED.values()),
        paths=FrozenList((
            ".github/**",
            "action.yml",
            "action.yaml",
            EXCEPTIONS,
        )),
    )


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def links_key(context: Context) -> str | None:
    taken = context.snapshot
    if taken is None:
        return None
    if not taken.prefix:
        return ""
    return f"{taken.prefix}:{sha256(records(taken.worktree))}"


def misplaced(root: str, scope: Scope) -> FrozenList[str]:
    declared = read(root, SUITES)
    placed = placement.load(
        optional(decode_toml, declared, placement.DocsDocument)
    )
    parts = load_parts(
        optional(decode_toml, declared, PartDocument), FrozenList(LANGUAGES)
    )
    return placed.problems or placement.misplaced(
        scope, placed.placement, FrozenList(part.path for part in parts.entries)
    )


def linked(root: str, scope: Scope) -> Outcome:
    sources = texts(root, scope.sources)
    return summarized(
        misplaced(root, scope)
        + doc_links.findings(
            scope, sources | texts(root, doc_links.targets(scope, sources))
        )
    )


def defined(root: str, scope: Scope) -> Outcome:
    return glossary.run(scope, texts(root, glossary.documents(scope)))


def documented(
    check: str,
    judge: Callable[[str, Scope], Outcome],
    context: Context,
    _: Sequence[str],
) -> Verdict:
    taken = context.snapshot
    if taken is None:
        return NO_WORKTREE
    index = records(taken.worktree).decode(errors="surrogateescape")
    scope = scope_of(index, taken.prefix)
    return ruled(context, check, partial(judge, taken.root, scope))


def tracked(taken: Snapshot) -> FrozenList[Entry]:
    return taken.worktree if tracks_modes(taken.root) else FrozenList()


def mode_key(context: Context) -> str | None:
    taken = context.snapshot
    return (
        script_mode.mode_version(
            records(taken.index),
            records(tracked(taken)),
            blob_name(str(Path(taken.root, EXCEPTIONS))),
        )
        if taken is not None
        else None
    )


def files(entries: Sequence[Entry]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}") for entry in entries
    )


def executable(context: Context, _: Sequence[str]) -> Verdict:
    taken = context.snapshot
    if taken is None:
        return NO_WORKTREE
    worktree = tracked(taken)
    staged = shebangs(taken.root, taken.index)
    modes = Modes(
        files(taken.index),
        FrozenOrderedSet(staged),
        files(worktree),
        scripts(taken.root, worktree),
        staged,
    )
    try:
        excepted = exceptions_at(taken.root)
    except InvalidInputError as error:
        return undecoded(context, "mode", error)
    return told(context, "mode", script_mode.checked(modes, excepted))


def project_paths(taken: Snapshot) -> FrozenList[str]:
    return FrozenList(entry.path for entry in project(taken))


def parts_key(context: Context) -> str | None:
    taken = context.snapshot
    return (
        part_coverage.coverage_version(project_paths(taken))
        if taken is not None
        else None
    )


def coverage(
    paths: Sequence[str], declared: str | None, excepted: Exceptions
) -> Outcome:
    loaded = load_parts(
        optional(decode_toml, declared, PartDocument), FrozenList(LANGUAGES)
    )
    if loaded.problems:
        return summarized(loaded.problems)
    if not loaded.entries:
        return summarized(FrozenList(), "No parts declared")
    return part_coverage.checked(
        paths,
        FrozenList(
            Gated(part.language, part.path)
            for part in loaded.entries
            if not part.checks
        ),
        excepted,
    )


def gated(context: Context, taken: Snapshot) -> Outcome:
    return coverage(
        project_paths(taken),
        read(context.project, SUITES),
        exceptions_at(context.project),
    )


def covered(context: Context, _: Sequence[str]) -> Verdict:
    taken = context.snapshot
    if taken is None:
        return NO_WORKTREE
    try:
        outcome = gated(context, taken)
    except InvalidInputError as error:
        return undecoded(context, "parts", error)
    return told(context, "parts", outcome)


def duplication_version(context: Context) -> str:
    pin = required(context.pins, "JSCPD")
    base = context.duplication_base
    return f"{pin} {base}" if base else pin


def duplication(context: Context, formats: str) -> Unit:
    base = context.duplication_base
    return Unit(
        "duplication",
        "commit" if base else "release",
        "project",
        Command(
            FrozenList((
                "npx",
                "-y",
                f"jscpd@{required(context.pins, 'JSCPD')}",
                "--config",
                Path(context.standards, "jscpd.json").as_posix(),
                "--format",
                formats,
                *(
                    (
                        "--baseline-from-ref",
                        base,
                        "--fail-on-new-clones=0",
                        "--no-tips",
                    )
                    if base
                    else ("--silent",)
                ),
                ".",
            ))
        ),
        version=duplication_version,
    )


def volume(extensions: str) -> Unit:
    return Unit(
        "volume",
        "release",
        "project",
        Command(
            FrozenList((
                "scc",
                "--exclude-dir",
                UNCOUNTED,
                "--include-ext",
                extensions,
                "--no-cocomo",
                ".",
            ))
        ),
        tools=FrozenList(("SCC",)),
    )


@dataclass(frozen=True, slots=True)
class Trees:
    project: str | None
    standards: str | None


def logged_text(path: str) -> str:
    found = Path(path)
    return (
        found.read_bytes().decode(errors="replace") if found.is_file() else ""
    )


def tree(directory: str) -> str | None:
    taken = worktree(directory)
    return taken.tree if taken else None


def trees(context: Context) -> Trees:
    return Trees(tree(context.project), tree(context.standards))


def began(context: Context) -> Trees | None:
    return trees(context) if context.snapshot else None


def drifted(context: Context, since: Trees | None) -> bool:
    taken = context.snapshot
    return (
        taken is not None and since is not None and since.project != taken.tree
    )


def moved(context: Context, since: Trees | None) -> bool:
    return since is not None and trees(context) != since


def changed(context: Context, check: str) -> Verdict:
    with Path(log_of(context, check)).open("ab") as log:
        _ = log.write(f"error: {CHANGED}; {RERUN}\n".encode())
    return MEASURED


def unchanged(context: Context, check: str, *, drift: bool) -> None:
    if drift:
        raise StoppedError(changed(context, check))


def named(since: Trees) -> FrozenList[str]:
    return FrozenList((str(since.project), str(since.standards)))


def cached(stamped: Path, since: Trees | None) -> int | None:
    return (
        stamped_status(logged_text(str(stamped)), named(since))
        if since is not None
        else None
    )


@dataclass(frozen=True, slots=True)
class Scan:
    config: str
    files: FrozenList[str]


type Scans = Callable[[Context], Sequence[Scan]]


def written_in(context: Context, language: Language) -> FrozenList[str]:
    taken = context.snapshot
    if taken is None:
        return FrozenList()
    return FrozenList(
        entry.path
        for entry in project(taken)
        if language_of(entry.path) == language
    )


def scan_report(context: Context, number: int, scan: Scan) -> str:
    output = Path(context.logs, f"ast-grep-{number}.jsonl")
    status = captured(
        (
            "uvx",
            "-q",
            "--from",
            f"ast-grep-cli=={required(context.pins, 'AST_GREP')}",
            "ast-grep",
            "scan",
            "--config",
            scan.config,
            "--json=stream",
            "--include-metadata",
            "--",
            *scan.files,
        ),
        context.project,
        str(output),
        log_of(context, SLOP),
    )
    ensured(FAILED, condition=started(status, NO_UVX) <= 1)
    return logged_text(output.as_posix())


def ast_grep_report(context: Context, scans: Sequence[Scan]) -> str:
    return "".join(
        scan_report(context, number, scan)
        for number, scan in enumerate(scans)
        if scan.files
    )


@stopping
def scanned(scans: Scans, context: Context, _: Sequence[str]) -> Verdict:
    found = scans(context)
    report = ast_grep_report(context, found)
    judged = ast_grep.Scanned(
        report, FrozenList(path for scan in found for path in scan.files)
    )
    return ruled(
        context,
        SLOP,
        lambda: ast_grep.run(
            judged,
            exceptions_at(context.project),
            known(KINDS, ast_grep.wanted(report)),
        ),
    )


def remeasured(
    context: Context,
    records: Path,
    since: Trees | None,
    measure: Callable[[], Sequence[str]],
) -> int:
    stamped = Path(f"{records}.status")
    if (kept := cached(stamped, since)) is not None:
        return kept
    status = captured(
        measure(), context.project, str(records), f"{records}.stderr"
    )
    if since is not None:
        lines = (str(status), *named(since))
        _ = stamped.write_bytes("".join(f"{line}\n" for line in lines).encode())
    return status


def into(context: Context, check: str, name: str, argv: Sequence[str]) -> int:
    output = str(Path(context.logs, name))
    return captured(argv, context.project, output, log_of(context, check))


def repository_units(
    context: Context, policy: Step, scan: Step
) -> FrozenList[Unit]:
    worktree_checks = FrozenOrderedDict[
        str, tuple[Step, Fingerprint, tuple[str, ...]]
    ]({
        "doc-links": (partial(documented, "doc-links", linked), links_key, ()),
        "glossary": (partial(documented, "glossary", defined), links_key, ()),
        "mode": (executable, mode_key, (EXCEPTIONS,)),
        "parts": (covered, parts_key, (EXCEPTIONS, SUITES)),
    })
    return FrozenList((
        Unit("exceptions", "commit", "project", policy),
        Unit(SLOP, "commit", "project", scan, tools=FrozenList(("AST_GREP",))),
        workflow(context),
        *(
            Unit(
                check,
                "commit",
                "project",
                step if context.snapshot is not None else NO_WORKTREE,
                version=version,
                paths=FrozenList(paths),
            )
            for check, (step, version, paths) in worktree_checks.items()
        ),
    ))
