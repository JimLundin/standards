import hashlib
from dataclasses import dataclass
from functools import partial, wraps
from pathlib import Path, PurePosixPath
lazy from collections.abc import Callable, Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base import ast_grep
from checks.base.exceptions import EXCEPTIONS, RULES
from checks.base.git_index import File, listed, project, records
from checks.base.schema import InvalidInputError
from checks.base.sides import LANGUAGES, language_of
from checks.base.values import (
    Outcome,
    Verdict,
    required,
    stamped_status,
    summarized,
)
from checks.gates.judging import (
    Judge,
    applied,
    exceptions_at,
    read,
    ruled,
    texts,
    told,
    undecoded,
)
from checks.plan.declaration import Command, Unit
from checks.plan.parts import PartDocument, coverage
from checks.plan.parts import load as load_parts
from checks.plan.suites import SUITES
from checks.plan.tools import Tool
from checks.plan.units import digest, fingerprint, read_by_globs
from checks.plan.verdicts import (
    FAILED,
    StoppedError,
    ensured,
    settled,
    started,
    succeeded,
)
from checks.rules.docs import doc_links, glossary
from checks.rules.docs.doc_links import scope_of
from checks.rules.repository import markdown, policy, script_mode, workflows
from checks.rules.repository.script_mode import Modes
from checks.runtime.decoder import decode_toml, optional
from checks.runtime.git import scripts, shebangs, tracks_modes, worktree
from checks.runtime.process import captured
from checks.runtime.runner import log_of
from checks.runtime.schemas import KINDS, known, staged
lazy from checks.base.comments import Source
lazy from checks.base.exceptions import Exceptions, Issue
lazy from checks.base.git_index import Entry, Snapshot
lazy from checks.base.schema import Records, Wanted
lazy from checks.base.sides import Language
lazy from checks.plan.declaration import Context, Fingerprint, Step
lazy from checks.rules.docs.doc_links import Scope
lazy from checks.rules.repository.drift import Configuration
lazy from checks.rules.repository.drift import Snapshot as Configured
lazy from checks.rules.repository.policy import Policy
lazy from checks.runtime.package import Readers
lazy from checks.runtime.schemas import Kinds

SCC = Tool(
    "SCC",
    FrozenList(("scc", "--version")),
    "go install github.com/boyter/scc/v4@v{}",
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


@dataclass(frozen=True, slots=True)
class Standard:
    configuration: Configuration
    drift: Callable[[Configured], Iterator[Issue]]
    wanted: Callable[[Configured], FrozenList[Wanted]]
    readers: Readers


def sources_of(
    standard: Standard, texts: Mapping[str, str]
) -> FrozenOrderedDict[str, Source]:
    return FrozenOrderedDict(
        (file, standard.readers.parse(file, text))
        for file, text in texts.items()
        if policy.is_source(standard.configuration, file)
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
    readers = standard.readers
    parsed = sources_of(standard, snapshot.project)
    exceptions = policy.exceptions_of(found, held)
    judged = policy.Judged(
        drifted,
        parsed,
        FrozenList(readers.findings(snapshot, parsed)),
        FrozenList(readers.suppressions(parsed, exceptions)),
    )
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
    asked = policy.asked(
        standard.configuration,
        Path(context.standards).as_posix(),
        paths,
        resolved,
        context.snapshot,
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


def parts_of(folder: str) -> FrozenList[str]:
    loaded = load_parts(
        optional(decode_toml, read(folder, SUITES), PartDocument),
        FrozenList(LANGUAGES),
    )
    return FrozenList(part.path for part in loaded.entries)


def scoped(taken: Snapshot) -> Scope:
    index = records(taken.worktree).decode(errors="surrogateescape")
    return scope_of(
        index,
        taken.prefix,
        FrozenList(
            "" if path == "." else f"{path}/" for path in parts_of(taken.root)
        ),
    )


def owned(scope: Scope, entries: Sequence[Entry]) -> FrozenList[Entry]:
    return FrozenList(entry for entry in entries if scope.owns(entry.path))


def link_texts(root: str, scope: Scope) -> FrozenOrderedDict[str, str]:
    sources = texts(root, scope.sources)
    return sources | texts(root, doc_links.targets(scope, sources))


def owned_key(
    reads: Callable[[Scope], Sequence[str]], context: Context
) -> str | None:
    taken = context.snapshot
    if taken is None:
        return None
    scope = scoped(taken)
    paths = FrozenOrderedSet(reads(scope))
    return fingerprint(
        files(
            FrozenList(entry for entry in taken.worktree if entry.path in paths)
        )
    )


def links_key(context: Context) -> str | None:
    taken = context.snapshot
    if taken is None:
        return None
    scope = scoped(taken)
    return digest((
        owned_key(markdown_files, context) or "",
        *doc_links.findings(scope, link_texts(taken.root, scope)),
    ))


def markdown_files(scope: Scope) -> FrozenList[str]:
    return scope.sources


def linked(root: str, scope: Scope) -> Outcome:
    return summarized(doc_links.findings(scope, link_texts(root, scope)))


def budgeted(root: str, scope: Scope) -> Outcome:
    return markdown.budgeted(
        FrozenOrderedDict(
            (path.removeprefix(scope.prefix), text)
            for path, text in texts(root, scope.sources).items()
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
    return ruled(context, check, partial(judge, taken.root, scoped(taken)))


def tracked(taken: Snapshot) -> FrozenList[Entry]:
    return taken.worktree if tracks_modes(taken.root) else FrozenList()


def mode_key(context: Context) -> str | None:
    taken = context.snapshot
    if taken is None:
        return None
    scope = scoped(taken)
    return digest((
        fingerprint(files(owned(scope, taken.index))),
        fingerprint(files(owned(scope, tracked(taken)))),
        read_by_globs(files(taken.worktree), (EXCEPTIONS,)),
    ))


def files(entries: Sequence[Entry]) -> FrozenList[File]:
    return FrozenList(
        File(entry.path, f"{entry.mode} {entry.blob}") for entry in entries
    )


def executable(context: Context, _: Sequence[str]) -> Verdict:
    taken = context.snapshot
    if taken is None:
        return NO_WORKTREE
    scope = scoped(taken)
    index = owned(scope, taken.index)
    worktree = owned(scope, tracked(taken))
    staged = shebangs(taken.root, index)
    modes = Modes(
        files(index),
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
    return FrozenList(
        entry.path
        for entry in project(taken)
        if language_of(entry.path) is not None
    )


def holder(folders: Sequence[str], path: str) -> str:
    return max(
        (
            folder
            for folder in folders
            if PurePosixPath(path).is_relative_to(folder)
        ),
        key=len,
        default=path,
    )


def parts_key(context: Context) -> str | None:
    taken = context.snapshot
    if taken is None:
        return None
    folders = parts_of(context.project)
    return digest((
        read_by_globs(files(project(taken)), (EXCEPTIONS, SUITES)),
        *FrozenOrderedSet(
            f"{language_of(path)} {holder(folders, path)}"
            for path in project_paths(taken)
        ),
    ))


def declared_coverage(
    paths: Sequence[str], declared: str | None, excepted: Exceptions
) -> Outcome:
    loaded = load_parts(
        optional(decode_toml, declared, PartDocument), FrozenList(LANGUAGES)
    )
    return coverage(loaded, paths, excepted)


def gated(context: Context, taken: Snapshot) -> Outcome:
    return declared_coverage(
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
    return required(context.pins, "JSCPD")


def duplication(context: Context, formats: str) -> Unit:
    return Unit(
        "duplication",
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
                "--silent",
                ".",
            ))
        ),
        version=duplication_version,
    )


def volume(extensions: str) -> Unit:
    return Unit(
        "volume",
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
        log_of(context, RULES),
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
        report,
        FrozenList(path for scan in found for path in scan.files),
        FrozenOrderedSet(
            rule.stem
            for scan in found
            for rule in Path(scan.config).parent.glob("rules/*.yml")
        ),
    )
    return ruled(
        context,
        RULES,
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
    context: Context, policy: Step, scan: Step, rules: Sequence[str]
) -> FrozenList[Unit]:
    worktree_checks = FrozenOrderedDict[str, tuple[Step, Fingerprint]]({
        "doc-links": (partial(documented, "doc-links", linked), links_key),
        "glossary": (
            partial(documented, "glossary", defined),
            partial(owned_key, glossary.documents),
        ),
        "markdown": (
            partial(documented, "markdown", budgeted),
            partial(owned_key, markdown_files),
        ),
        "mode": (executable, mode_key),
        "parts": (covered, parts_key),
    })
    return FrozenList((
        Unit("exceptions", "project", policy),
        Unit(
            RULES,
            "project",
            scan,
            tools=FrozenList(("AST_GREP",)),
            paths=FrozenList((*rules, EXCEPTIONS)),
        ),
        workflow(context),
        *(
            Unit(
                check,
                "project",
                step if context.snapshot is not None else NO_WORKTREE,
                inputs=inputs,
            )
            for check, (step, inputs) in worktree_checks.items()
        ),
    ))
