from concurrent.futures import ProcessPoolExecutor
from os import utime
from pathlib import Path
from time import monotonic, sleep
from typing import Final

import pygit2
import pytest
from standards_testkit.helpers import GIT, ok
from std.collections import FrozenList, FrozenOrderedDict
from std.result import Err

from checks.base.git_index import GitFailure
from checks.runtime import notes
from checks.runtime.git import repository
from checks.runtime.process import run
lazy from checks.runtime.git import Repository

FIRST: Final = "1" * 40
SECOND: Final = "2" * 40
THIRD: Final = "ab" * 20
RUN: Final = "python lint"
BATCH: Final = 10_000
BATCH_SECONDS: Final = 5.0
REJECT: Final = """\
#!/bin/sh
echo attempt >>"$GIT_DIR/attempts"
[ "$(wc -l <"$GIT_DIR/attempts")" -gt {rejections} ]
"""
ALWAYS: Final = 99
MANY: Final = 300
SPREAD: Final = 0x9E3779B97F4A7C15F39CC0605CEDC8341082276B
SPACE: Final = 2**160
FAN: Final = 2
HELD: Final = 0.5
UNFOUND: Final = FrozenOrderedDict({"PATH": ""})


def git(directory: str | Path, *arguments: str) -> str:
    return fed(directory, None, *arguments)


def fed(directory: str | Path, text: str | None, *arguments: str) -> str:
    done = run("git", "-C", str(directory), *arguments, stdin=text, env=GIT)
    done.check_returncode()
    return done.stdout


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    _ = pygit2.init_repository(str(tmp_path / "origin.git"), bare=True)
    return tmp_path / "origin.git"


def opened(directory: str | Path) -> Repository:
    return ok(repository(str(directory)))


def local(origin: Path, name: str) -> Repository:
    _ = pygit2.init_repository(str(origin.parent / name))
    return opened(origin.parent / name)


def clone(origin: Path, name: str) -> Repository:
    repo = local(origin, name)
    _ = repo.remotes.create("origin", str(origin))
    return repo


def hook(origin: Path, rejections: int) -> None:
    path = origin / "hooks/pre-receive"
    _ = path.write_text(REJECT.format(rejections=rejections), newline="\n")
    path.chmod(0o755)


def attempts(origin: Path) -> int:
    return len((origin / "attempts").read_text().splitlines())


def git_record(directory: str | Path, key: str, message: str) -> None:
    add = ("notes", f"--ref={notes.REF}", "add", "-f", "-m", message, key)
    _ = git(directory, *add)


def listed(directory: str | Path) -> FrozenList[str]:
    return FrozenList(git(directory, "notes", "--ref=checks", "list").split())


def message(directory: str | Path, key: str) -> FrozenList[str]:
    shown = git(directory, "notes", f"--ref={notes.REF}", "show", key)
    return FrozenList(shown.splitlines())


def tree(directory: str | Path) -> str:
    return git(directory, "rev-parse", f"{notes.REF}^{{tree}}")


def test_a_recorded_pass_is_looked_up_by_its_key(origin: Path) -> None:
    project = clone(origin, "project")
    assert notes.lookup(project) == ()
    recorded = notes.record(
        project, message=RUN, passes=((FIRST, "python lint ."), (SECOND, "x"))
    )
    assert recorded == (FIRST, SECOND)
    assert notes.lookup(project) == (FIRST, SECOND)
    assert message(project.workdir, FIRST) == ("python lint .",)


def test_passes_git_notes_recorded_are_looked_up(origin: Path) -> None:
    project = local(origin, "project")
    for key in (SECOND, THIRD, FIRST):
        git_record(project.workdir, key, f"python lint {key}")
    assert notes.lookup(project) == (FIRST, SECOND, THIRD)
    assert listed(project.workdir)[1::2] == (FIRST, SECOND, THIRD)


def test_passes_recorded_here_are_the_notes_git_would_write(
    origin: Path,
) -> None:
    here, cli = local(origin, "here"), local(origin, "cli")
    passes = ((SECOND, "rust lint ."), (FIRST, "python lint ."), (THIRD, "x"))
    assert notes.record(here, message=RUN, passes=passes) == (
        SECOND,
        FIRST,
        THIRD,
    )
    for key, text in passes:
        git_record(cli.workdir, key, text)
    assert listed(here.workdir) == listed(cli.workdir)
    assert tree(here.workdir) == tree(cli.workdir)
    assert message(here.workdir, SECOND) == ("rust lint .",)
    note, *_ = listed(here.workdir)
    assert git(here.workdir, "cat-file", "-p", note) == "python lint .\n"


def test_each_side_replaces_a_pass_the_other_recorded(origin: Path) -> None:
    project = local(origin, "project")
    git_record(project.workdir, FIRST, "python lint .")
    assert notes.record(
        project, message=RUN, passes=((FIRST, "python format ."),)
    ) == (FIRST,)
    assert message(project.workdir, FIRST) == ("python format .",)
    git_record(project.workdir, FIRST, "python types .")
    assert message(project.workdir, FIRST) == ("python types .",)
    assert notes.lookup(project) == (FIRST,)


def test_recording_starts_no_git_process(origin: Path) -> None:
    project = local(origin, "project")
    assert notes.record(
        project, message=RUN, passes=((FIRST, "python lint ."),)
    ) == (FIRST,)
    assert notes.lookup(project) == (FIRST,)
    assert notes.fetch(project, environment=UNFOUND) is None
    assert notes.push(project, environment=UNFOUND) is None


@pytest.mark.parametrize(
    "key", FrozenList(("1" * 41, "1" * 39, "A" * 40, "g" * 40, "HEAD", ""))
)
def test_a_key_that_is_no_object_id_is_not_recorded(
    origin: Path, key: str
) -> None:
    project = local(origin, "project")
    assert (
        notes.record(project, message=RUN, passes=((key, "python lint ."),))
        == ()
    )
    assert notes.lookup(project) == ()


def lock_of(project: Repository) -> Path:
    lock = Path(project.path) / f"{notes.REF}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    return lock


def test_a_pass_that_cannot_be_written_is_not_reported(origin: Path) -> None:
    project = local(origin, "project")
    assert notes.record(
        project, message=RUN, passes=((FIRST, "python lint ."),)
    ) == (FIRST,)
    lock = lock_of(project)
    with lock.open("w"):
        assert (
            notes.record(
                project,
                message=RUN,
                passes=((SECOND, "python lint ."),),
                patience=0.2,
            )
            == ()
        )
    lock.unlink()
    assert notes.lookup(project) == (FIRST,)


def recorded_first(directory: str) -> FrozenList[str]:
    return notes.record(
        opened(directory), message=RUN, passes=((FIRST, "python lint ."),)
    )


def test_a_pass_waits_for_the_lock_its_holder_releases(origin: Path) -> None:
    project = local(origin, "project")
    lock = lock_of(project)
    with ProcessPoolExecutor(max_workers=1) as pool:
        assert pool.submit(len, project.workdir).result()
        with lock.open("w"):
            waiting = pool.submit(recorded_first, project.workdir)
            sleep(HELD)
        lock.unlink()
        assert waiting.result() == (FIRST,)
    assert notes.lookup(project) == (FIRST,)


def test_a_lock_its_holder_left_behind_is_recovered(origin: Path) -> None:
    project = local(origin, "project")
    lock = lock_of(project)
    _ = lock.write_text("")
    utime(lock, (0, 0))
    assert notes.record(
        project, message=RUN, passes=((FIRST, "python lint ."),)
    ) == (FIRST,)
    assert not lock.exists()
    assert notes.lookup(project) == (FIRST,)


def test_notes_that_cannot_be_read_are_not_an_empty_list(origin: Path) -> None:
    project = local(origin, "project")
    _ = (Path(project.workdir) / "file").write_text("x")
    blob = git(project.workdir, "hash-object", "-w", "file").strip()
    _ = git(project.workdir, "update-ref", notes.REF, blob)
    assert notes.lookup(project) is None


def test_passes_are_read_from_and_recorded_into_the_folders_git_fans_out(
    origin: Path,
) -> None:
    project = local(origin, "project")
    keys = FrozenList(
        f"{number * SPREAD % SPACE:040x}" for number in range(MANY)
    )
    blob = fed(project.workdir, "x\n", "hash-object", "-w", "--stdin").strip()
    staged = "".join(
        f"100644 {blob}\t{key[:FAN]}/{key[FAN:]}\n" for key in keys
    )
    _ = fed(project.workdir, staged, "update-index", "--index-info")
    made = git(project.workdir, "write-tree").strip()
    commit = git(project.workdir, "commit-tree", "-m", "x", made)
    _ = git(project.workdir, "update-ref", notes.REF, commit.strip())
    assert "/" in git(
        project.workdir, "ls-tree", "-r", "--name-only", notes.REF
    )
    assert notes.lookup(project) == listed(project.workdir)[1::2]
    assert sorted(notes.lookup(project) or ()) == sorted(keys)
    known, *_ = keys
    passes = ((known, "python lint ."), (FIRST, "python format ."))
    assert notes.record(project, message=RUN, passes=passes) == (known, FIRST)
    assert notes.lookup(project) == listed(project.workdir)[1::2]
    assert sorted(notes.lookup(project) or ()) == sorted((*keys, FIRST))
    assert message(project.workdir, known) == ("python lint .",)
    assert message(project.workdir, FIRST) == ("python format .",)


def test_a_file_in_the_notes_tree_that_is_no_note_is_not_a_pass(
    origin: Path,
) -> None:
    project = local(origin, "project")
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    blob = git(project.workdir, "rev-parse", f"{notes.REF}:{FIRST}").strip()
    entries = f"100644 blob {blob}\t{FIRST}\n100644 blob {blob}\tREADME\n"
    made = fed(project.workdir, entries, "mktree").strip()
    commit = git(project.workdir, "commit-tree", "-m", "x", made)
    _ = git(project.workdir, "update-ref", notes.REF, commit.strip())
    assert notes.lookup(project) == (FIRST,)
    assert listed(project.workdir)[1::2] == (FIRST,)


def test_notes_commits_carry_the_standards_identity(origin: Path) -> None:
    project = clone(origin, "project")
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    author = git(project.workdir, "log", "-1", "--format=%an <%ae>", notes.REF)
    assert author.strip() == "standards <checks@standards.invalid>"
    committer = git(
        project.workdir, "log", "-1", "--format=%cn <%ce>", notes.REF
    )
    assert committer == author


def test_a_project_without_origin_keeps_its_notes_local(origin: Path) -> None:
    project = local(origin, "local")
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    assert not notes.has_origin(project)
    assert notes.fetch(project, environment=GIT) is None
    assert notes.push(project, environment=GIT) is None
    assert notes.lookup(project) == (FIRST,)


def test_only_the_remote_named_origin_is_the_origin(origin: Path) -> None:
    project = local(origin, "project")
    _ = git(project.workdir, "remote", "add", "upstream", str(origin))
    assert not notes.has_origin(project)
    _ = git(project.workdir, "remote", "add", "origin", str(origin))
    assert notes.has_origin(project)


def test_fetching_from_an_origin_without_notes_fails(origin: Path) -> None:
    project = clone(origin, "project")
    failed = notes.fetch(project, environment=GIT)
    assert failed is not None
    assert failed.operation == "git fetch"
    assert "couldn't find remote ref refs/notes/checks" in failed.diagnostic
    assert notes.lookup(project) == ()


def test_an_origin_without_notes_is_accepted_when_asked(origin: Path) -> None:
    project = clone(origin, "project")
    assert notes.fetch(project, environment=GIT, absent_ok=True) is None
    assert notes.lookup(project) == ()


def test_a_failed_fetch_keeps_the_diagnostic_of_git(origin: Path) -> None:
    project = local(origin, "project")
    missing = origin.parent / "missing.git"
    _ = git(project.workdir, "remote", "add", "origin", str(missing))
    for absent_ok in (False, True):
        failed = notes.fetch(project, environment=GIT, absent_ok=absent_ok)
        assert failed is not None
        assert failed.operation == "git fetch"
        assert "does not appear to be a git repository" in failed.diagnostic
        assert failed.diagnostic == failed.diagnostic.strip()


def test_a_failed_merge_is_named_with_its_diagnostic(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(first, environment=GIT) is None
    _ = (Path(second.workdir) / "file").write_text("x")
    blob = git(second.workdir, "hash-object", "-w", "file").strip()
    _ = git(second.workdir, "update-ref", notes.REF, blob)
    failed = notes.fetch(second, environment=GIT, absent_ok=True)
    assert failed is not None
    assert failed.operation == "git notes merge"
    assert failed.diagnostic.startswith("fatal: ")


def test_a_diagnostic_never_shows_the_credential_of_a_url() -> None:
    told = (
        "fatal: unable to access 'https://bot:s3cret@example.invalid/a.git/'\n"
    )
    assert notes.redacted(told) == (
        "fatal: unable to access 'https://***@example.invalid/a.git/'"
    )
    assert notes.redacted("https://user:p@ss@example.com/x.git") == (
        "https://***@example.com/x.git"
    )
    plain = (
        "fatal: '/tmp/a@b/missing.git' does not appear to be a git repository"
    )
    assert notes.redacted(plain) == plain


def test_a_pushed_pass_is_fetched_by_another_clone(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(first, environment=GIT) is None
    assert notes.lookup(second) == ()
    assert notes.fetch(second, environment=GIT) is None
    assert notes.lookup(second) == (FIRST,)
    assert listed(origin) == listed(first.workdir)


def test_a_pass_git_notes_pushed_is_fetched_here(origin: Path) -> None:
    cli, here = clone(origin, "cli"), clone(origin, "here")
    git_record(cli.workdir, FIRST, "python lint .")
    _ = git(cli.workdir, "push", "-q", "origin", notes.REF)
    _ = notes.record(here, message=RUN, passes=((SECOND, "python format ."),))
    assert notes.fetch(here, environment=GIT) is None
    assert notes.lookup(here) == (FIRST, SECOND)
    assert notes.push(here, environment=GIT) is None
    assert listed(origin)[1::2] == (FIRST, SECOND)


def test_notes_are_kept_from_a_subfolder_and_a_linked_worktree(
    origin: Path,
) -> None:
    project = clone(origin, "project")
    folder = Path(project.workdir) / "packages/core"
    folder.mkdir(parents=True)
    _ = git(project.workdir, "commit", "-q", "--allow-empty", "-m", "x")
    linked = origin.parent / "linked"
    _ = git(project.workdir, "worktree", "add", "-q", str(linked))
    assert notes.record(
        opened(folder), message=RUN, passes=((FIRST, "python lint ."),)
    ) == (FIRST,)
    assert notes.push(opened(linked), environment=GIT) is None
    assert notes.lookup(opened(linked)) == (FIRST,)
    assert listed(origin)[1::2] == (FIRST,)
    assert notes.fetch(opened(folder), environment=GIT) is None


def test_a_push_behind_origin_merges_and_retries(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    _ = notes.record(second, message=RUN, passes=((SECOND, "python format ."),))
    assert notes.push(first, environment=GIT) is None
    assert notes.push(second, environment=GIT) is None
    assert notes.lookup(opened(origin)) == (FIRST, SECOND)
    assert notes.lookup(second) == (FIRST, SECOND)


def test_notes_recorded_at_once_under_one_key_merge_by_union(
    origin: Path,
) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(
        first, message=RUN, passes=((FIRST, "rust lint b"), (SECOND, "same"))
    )
    _ = notes.record(
        second, message=RUN, passes=((FIRST, "rust lint a"), (SECOND, "same"))
    )
    _ = notes.record(second, message=RUN, passes=((THIRD, "only here"),))
    assert notes.push(first, environment=GIT) is None
    assert notes.push(second, environment=GIT) is None
    assert message(origin, FIRST) == ("rust lint a", "rust lint b")
    assert message(origin, SECOND) == ("same",)
    assert notes.fetch(first, environment=GIT) is None
    assert message(first.workdir, FIRST) == ("rust lint a", "rust lint b")
    assert notes.lookup(first) == (FIRST, SECOND, THIRD)
    assert tree(first.workdir) == tree(origin)


def test_a_rejected_push_is_retried_twice(origin: Path) -> None:
    hook(origin, notes.PUSH_ATTEMPTS - 1)
    project = clone(origin, "project")
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(project, environment=GIT) is None
    assert attempts(origin) == notes.PUSH_ATTEMPTS
    assert notes.lookup(opened(origin)) == (FIRST,)


def test_a_push_origin_keeps_rejecting_fails_after_three_attempts(
    origin: Path,
) -> None:
    hook(origin, ALWAYS)
    project = clone(origin, "project")
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    failed = notes.push(project, environment=GIT)
    assert failed is not None
    assert failed.operation == "git push"
    assert "pre-receive hook declined" in failed.diagnostic
    assert (notes.PUSH_ATTEMPTS, attempts(origin)) == (3, 3)
    assert notes.lookup(opened(origin)) == ()


def test_a_last_failed_push_still_merges_what_origin_holds(
    origin: Path,
) -> None:
    first = clone(origin, "first")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(first, environment=GIT) is None
    second = clone(origin, "second")
    _ = notes.record(second, message=RUN, passes=((SECOND, "python lint ."),))
    assert notes.push(second, environment=GIT, attempts=1) is not None
    assert notes.lookup(second) == (FIRST, SECOND)


def test_a_push_that_lands_is_not_repeated(origin: Path) -> None:
    hook(origin, 0)
    project = clone(origin, "project")
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(project, environment=GIT) is None
    assert attempts(origin) == 1


def test_a_folder_outside_git_is_no_repository(tmp_path: Path) -> None:
    assert repository(str(tmp_path)) == Err(
        GitFailure(message=f"no Git repository at {tmp_path}")
    )


def test_a_failed_fetch_and_push_are_failures(origin: Path) -> None:
    project = clone(origin, "project")
    assert notes.fetch(project, environment=GIT) is not None
    assert notes.fetch(project, environment=GIT, absent_ok=True) is None
    hook(origin, ALWAYS)
    _ = notes.record(project, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(project, environment=GIT) is not None


def test_a_failed_fetch_tells_why_even_when_absent_notes_are_accepted(
    origin: Path,
) -> None:
    project = local(origin, "project")
    missing = origin.parent / "missing.git"
    _ = git(project.workdir, "remote", "add", "origin", str(missing))
    failed = notes.fetch(project, environment=GIT, absent_ok=True)
    assert failed is not None
    assert failed.operation == "git fetch"
    told = f"fatal: '{missing}' does not appear to be"
    assert failed.diagnostic.startswith(told)
    assert failed.diagnostic.endswith("and the repository exists.")
    assert failed.diagnostic.count(told) == 2


def writer(directory: str, start: int) -> None:
    passes = ((f"{start + n:040x}", "python lint .") for n in range(MANY))
    _ = notes.record(opened(directory), message=RUN, passes=passes)


def test_two_runs_writing_at_once_keep_every_pass(origin: Path) -> None:
    project = local(origin, "project")
    with ProcessPoolExecutor(max_workers=FAN) as pool:
        _ = FrozenList(pool.map(writer, (project.workdir,) * FAN, (0, MANY)))
    assert len(notes.lookup(project) or ()) == FAN * MANY


def commits(directory: str | Path) -> int:
    return int(git(directory, "rev-list", "--count", notes.REF))


def test_a_note_name_is_a_key_cut_to_an_object_name() -> None:
    assert notes.note_name(FIRST) == FIRST
    assert notes.note_name(FIRST + "2" * 24) == FIRST
    assert notes.note_name("ab" * 32) == THIRD
    assert notes.note_name("1" * 63) is None
    assert notes.note_name("A" * 40) is None


def test_a_sha256_key_is_recorded_under_its_first_forty_digits(
    origin: Path,
) -> None:
    project = local(origin, "project")
    key = "ab" * 32
    assert notes.record(
        project, message=RUN, passes=((key, "python lint ."),)
    ) == (THIRD,)
    assert notes.lookup(project) == (THIRD,)
    assert message(project.workdir, THIRD) == ("python lint .",)


def test_a_check_run_writes_its_passes_in_one_commit(origin: Path) -> None:
    project = local(origin, "project")
    passes = ((FIRST, "python lint a"), (SECOND, "python lint b"))
    _ = notes.record(project, message=RUN, passes=passes)
    assert commits(project.workdir) == 1
    _ = notes.record(project, message="python format", passes=((THIRD, "c"),))
    assert commits(project.workdir) == 2
    assert notes.lookup(project) == (FIRST, SECOND, THIRD)
    subject = git(project.workdir, "log", "-1", "--format=%s", notes.REF)
    assert subject.strip() == "python format"


def test_ten_thousand_passes_are_one_commit(origin: Path) -> None:
    project = local(origin, "project")
    keys = FrozenList(
        f"{number * SPREAD % SPACE:040x}" for number in range(1, BATCH + 1)
    )
    passes = ((key, f"python lint {key[:8]}") for key in keys)
    start = monotonic()
    recorded = notes.record(project, message=RUN, passes=passes)
    took = monotonic() - start
    assert recorded == keys
    assert commits(project.workdir) == 1
    assert sorted(notes.lookup(project) or ()) == sorted(keys)
    assert took < BATCH_SECONDS
    *_, known = keys
    assert message(project.workdir, known) == (f"python lint {known[:8]}",)


def recording(directory: str | Path, text: str) -> str:
    blob = fed(directory, text, "hash-object", "-w", "--stdin").strip()
    note = ("notes", "--ref=librarian-recordings", "add", "-f", "-m", text)
    _ = git(directory, *note, blob)
    return blob


def recorded(directory: str | Path, blob: str) -> str:
    shown = ("notes", "--ref=librarian-recordings", "show", blob)
    return git(directory, *shown).strip()


def test_a_recording_travels_with_the_passes(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    blob = recording(first.workdir, '{"test": 1}')
    assert notes.recordings_unpushed(first)
    assert notes.push(first, environment=GIT) is None
    assert notes.fetch(second, environment=GIT) is None
    assert recorded(second.workdir, blob) == '{"test": 1}'
    assert not notes.recordings_unpushed(second)


def test_a_clashing_recording_resolves_to_the_one_of_origin(
    origin: Path,
) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    blob = recording(first.workdir, '{"symbols": ["a"]}')
    assert notes.push(first, environment=GIT) is None
    _ = notes.record(second, message=RUN, passes=((SECOND, "python lint ."),))
    mine = '{"symbols": ["b"]}'
    note = ("notes", "--ref=librarian-recordings", "add", "-m", mine, blob)
    _ = git(second.workdir, *note)
    assert notes.fetch(second, environment=GIT) is None
    assert recorded(second.workdir, blob) == '{"symbols": ["a"]}'


def test_an_origin_without_recordings_still_fetches_passes(
    origin: Path,
) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, message=RUN, passes=((FIRST, "python lint ."),))
    assert notes.push(first, environment=GIT) is None
    assert notes.fetch(second, environment=GIT) is None
    assert notes.lookup(second) == (FIRST,)
    assert not notes.recordings_unpushed(second)
