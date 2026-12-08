import re
from dataclasses import dataclass
from pathlib import Path
lazy from collections.abc import Iterable

from ordered.types import FrozenList

from checks.runtime.git import annotate, annotated, git, has_remote, top
lazy from checks.runtime.git import Repository

REF = "refs/notes/checks"
FETCHED = "refs/notes/origin/checks"
REFSPEC = f"+{REF}:{FETCHED}"
BUNDLED = "refs/notes/bundled/checks"
BUNDLES = "STANDARDS_PASSES_BUNDLES"
UNION = "cat_sort_uniq"
PUSH_ATTEMPTS = 3
REF_ABSENT = 2
KEY = re.compile(r"[0-9a-fA-F]{40}")
USERINFO = re.compile(r"(?<=://)[^/\s]+@")


@dataclass(frozen=True, slots=True)
class Failure:
    operation: str
    diagnostic: str


def redacted(diagnostic: str) -> str:
    return USERINFO.sub("***@", diagnostic).strip()


def attempt(
    repo: Repository, operation: str, *arguments: str
) -> Failure | None:
    done = git(top(repo), *arguments)
    if done.returncode == 0:
        return None
    return Failure(f"git {operation}", redacted(done.stderr))


def has_origin(repo: Repository) -> bool:
    return has_remote(repo, "origin")


def lookup(repo: Repository) -> FrozenList[str] | None:
    return annotated(repo, REF)


def record(
    repo: Repository, passes: Iterable[tuple[str, str]]
) -> FrozenList[str]:
    return FrozenList(
        key
        for key, message in passes
        if KEY.fullmatch(key) and annotate(repo, REF, key, f"{message}\n")
    )


def probed(repo: Repository, failed: Failure) -> Failure | None:
    probe = git(top(repo), "ls-remote", "--exit-code", "origin", REF)
    if probe.returncode == REF_ABSENT:
        return None
    told = (failed.diagnostic, redacted(probe.stderr))
    return Failure(failed.operation, "\n".join(filter(None, told)))


def excused(
    repo: Repository, failed: Failure, *, absent_ok: bool
) -> Failure | None:
    return probed(repo, failed) if absent_ok else failed


def fetch(repo: Repository, *, absent_ok: bool = False) -> Failure | None:
    if not has_origin(repo):
        return None
    failed = attempt(repo, "fetch", "fetch", "origin", REFSPEC)
    if failed is not None:
        return excused(repo, failed, absent_ok=absent_ok)
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    return attempt(repo, "notes merge", *merge)


def pushed(repo: Repository, attempts: int) -> Failure | None:
    failed = attempt(repo, "push", "push", "origin", REF)
    if failed is None:
        return None
    _ = fetch(repo)
    return pushed(repo, attempts - 1) if attempts > 1 else failed


def push(repo: Repository, attempts: int = PUSH_ATTEMPTS) -> Failure | None:
    if not has_origin(repo):
        return None
    return pushed(repo, attempts)


def push_recorded(repo: Repository | None) -> Failure | None:
    if repo is None or lookup(repo) == FrozenList():
        return None
    return push(repo)


def since(repo: Repository) -> FrozenList[str]:
    return FrozenList((f"^{FETCHED}",) if FETCHED in repo.references else ())


def unshared(repo: Repository) -> str:
    newest = ("rev-list", "--max-count=1", REF, *since(repo))
    return git(top(repo), *newest).stdout.strip()


def bundle(repo: Repository, folder: str) -> Failure | None:
    tip = unshared(repo)
    if not tip:
        return None
    path = Path(folder).resolve()
    path.mkdir(parents=True, exist_ok=True)
    target = str(path / f"{tip}.bundle")
    create = ("bundle", "create", "-q", target, REF, *since(repo))
    return attempt(repo, "bundle", *create)


def kept(repo: Repository, folder: str | None) -> Failure | None:
    return bundle(repo, folder) if folder else push(repo)


def merged(repo: Repository, path: Path) -> Failure | None:
    fetched = ("fetch", "-q", str(path.resolve()), f"+{REF}:{BUNDLED}")
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, BUNDLED)
    return attempt(repo, "fetch", *fetched) or attempt(
        repo, "notes merge", *merge
    )


def bundles_in(folder: str) -> FrozenList[Path]:
    found = sorted(Path(folder).glob("*.bundle")) if folder else ()
    return FrozenList(found)


def unbundle(repo: Repository, folder: str) -> Failure | None:
    failures = (merged(repo, path) for path in bundles_in(folder))
    return next((failed for failed in failures if failed is not None), None)


def gathered(repo: Repository, folder: str) -> Failure | None:
    fetched = fetch(repo, absent_ok=True)
    return fetched or unbundle(repo, folder) or push_recorded(repo)


def shared(repo: Repository | None, folder: str) -> Failure | None:
    return gathered(repo, folder) if repo is not None else None
