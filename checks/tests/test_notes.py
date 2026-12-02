import subprocess
from pathlib import Path

import pytest
from ordered import FrozenList

from checks.base.values import Outcome
from checks.runtime import notes
from checks.runtime.git import IDENTITY, repository
from checks.runtime.notes import Reply
from tests.helpers import assert_names_the_fix
lazy from checks.runtime.git import Repository

FIRST = "1" * 40
SECOND = "2" * 40
THIRD = "ab" * 20
REJECT = """\
#!/bin/sh
echo attempt >>"$GIT_DIR/attempts"
[ "$(wc -l <"$GIT_DIR/attempts")" -gt {rejections} ]
"""
ALWAYS = 99
MANY = 300
SPREAD = 0x9E3779B97F4A7C15F39CC0605CEDC8341082276B
SPACE = 2**160
FAN = 2
FAILED = Reply(Outcome(status=1))


def git(directory: str | Path, *arguments: str) -> str:
    return subprocess.run(
        ("git", "-C", str(directory), *arguments),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def fed(directory: str | Path, text: str, *arguments: str) -> str:
    return subprocess.run(
        ("git", "-C", str(directory), *arguments),
        input=text,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.fixture
def origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "gitconfig"
    _ = empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("NAME", "EMAIL"):
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.delenv(f"GIT_{role}_{name}", raising=False)
    _ = git(tmp_path, "init", "-q", "--bare", "origin.git")
    return tmp_path / "origin.git"


def opened(directory: str | Path) -> Repository:
    repo = repository(str(directory))
    assert repo is not None
    return repo


def local(origin: Path, name: str) -> Repository:
    _ = git(origin.parent, "init", "-q", name)
    return opened(origin.parent / name)


def clone(origin: Path, name: str) -> Repository:
    repo = local(origin, name)
    _ = git(repo.workdir, "remote", "add", "origin", str(origin))
    return repo


def hook(origin: Path, rejections: int) -> None:
    path = origin / "hooks/pre-receive"
    _ = path.write_text(REJECT.format(rejections=rejections), newline="\n")
    path.chmod(0o755)


def attempts(origin: Path) -> int:
    return len((origin / "attempts").read_text().splitlines())


def bash_record(directory: str | Path, key: str, message: str) -> None:
    add = ("notes", f"--ref={notes.REF}", "add", "-f", "-m", message, key)
    _ = git(directory, *IDENTITY, *add)


def listed(directory: str | Path) -> FrozenList[str]:
    return FrozenList(git(directory, "notes", "--ref=checks", "list").split())


def message(directory: str | Path, key: str) -> FrozenList[str]:
    shown = git(directory, "notes", f"--ref={notes.REF}", "show", key)
    return FrozenList(shown.splitlines())


def tree(directory: str | Path) -> str:
    return git(directory, "rev-parse", f"{notes.REF}^{{tree}}")


def no_git(*_: str) -> None:
    pytest.fail("a git process was started")


def test_a_recorded_pass_is_looked_up_by_its_key(origin: Path) -> None:
    project = clone(origin, "project")
    assert notes.lookup(project) == ()
    recorded = notes.record(project, ((FIRST, "python lint ."), (SECOND, "x")))
    assert recorded == (FIRST, SECOND)
    assert notes.lookup(project) == (FIRST, SECOND)
    assert message(project.workdir, FIRST) == ("python lint .",)


def test_passes_the_bash_gate_recorded_are_looked_up(origin: Path) -> None:
    project = local(origin, "project")
    for key in (SECOND, THIRD, FIRST):
        bash_record(project.workdir, key, f"python lint {key}")
    assert notes.lookup(project) == (FIRST, SECOND, THIRD)
    assert listed(project.workdir)[1::2] == (FIRST, SECOND, THIRD)


def test_passes_recorded_here_are_the_notes_git_would_write(
    origin: Path,
) -> None:
    here, bash = local(origin, "here"), local(origin, "bash")
    passes = ((SECOND, "rust lint ."), (FIRST, "python lint ."), (THIRD, "x"))
    assert notes.record(here, passes) == (SECOND, FIRST, THIRD)
    for key, text in passes:
        bash_record(bash.workdir, key, text)
    assert listed(here.workdir) == listed(bash.workdir)
    assert tree(here.workdir) == tree(bash.workdir)
    assert message(here.workdir, SECOND) == ("rust lint .",)
    note, *_ = listed(here.workdir)
    assert git(here.workdir, "cat-file", "-p", note) == "python lint .\n"


def test_each_side_replaces_a_pass_the_other_recorded(origin: Path) -> None:
    project = local(origin, "project")
    bash_record(project.workdir, FIRST, "python lint .")
    assert notes.record(project, ((FIRST, "python format ."),)) == (FIRST,)
    assert message(project.workdir, FIRST) == ("python format .",)
    bash_record(project.workdir, FIRST, "python types .")
    assert message(project.workdir, FIRST) == ("python types .",)
    assert notes.lookup(project) == (FIRST,)


def test_recording_starts_no_git_process(
    origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = local(origin, "project")
    monkeypatch.setattr(notes, "git", no_git)
    assert notes.record(project, ((FIRST, "python lint ."),)) == (FIRST,)
    assert notes.lookup(project) == (FIRST,)
    assert notes.fetch(project) is None
    assert notes.push(project) is None


@pytest.mark.parametrize("key", ["1" * 64, "1" * 39, "g" * 40, "HEAD", ""])
def test_a_key_that_is_no_object_id_is_not_recorded(
    origin: Path, key: str
) -> None:
    project = local(origin, "project")
    assert notes.record(project, ((key, "python lint ."),)) == ()
    assert notes.lookup(project) == ()


def test_a_pass_that_cannot_be_written_is_not_reported(origin: Path) -> None:
    project = local(origin, "project")
    assert notes.record(project, ((FIRST, "python lint ."),)) == (FIRST,)
    lock = Path(project.path) / f"{notes.REF}.lock"
    _ = lock.write_text("")
    assert notes.record(project, ((SECOND, "python lint ."),)) == ()
    lock.unlink()
    assert notes.lookup(project) == (FIRST,)


def test_notes_that_cannot_be_read_are_not_an_empty_list(origin: Path) -> None:
    project = local(origin, "project")
    _ = (Path(project.workdir) / "file").write_text("x")
    blob = git(project.workdir, "hash-object", "-w", "file").strip()
    _ = git(project.workdir, "update-ref", notes.REF, blob)
    assert notes.lookup(project) is None
    assert notes.run(("lookup",), project.workdir) == Reply()
    assert notes.run(("lookup", "--strict"), project.workdir) == FAILED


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
    commit = git(project.workdir, *IDENTITY, "commit-tree", "-m", "x", made)
    _ = git(project.workdir, "update-ref", notes.REF, commit.strip())
    assert "/" in git(
        project.workdir, "ls-tree", "-r", "--name-only", notes.REF
    )
    assert notes.lookup(project) == listed(project.workdir)[1::2]
    assert sorted(notes.lookup(project) or ()) == sorted(keys)
    known, *_ = keys
    passes = ((known, "python lint ."), (FIRST, "python format ."))
    assert notes.record(project, passes) == (known, FIRST)
    assert notes.lookup(project) == listed(project.workdir)[1::2]
    assert sorted(notes.lookup(project) or ()) == sorted((*keys, FIRST))
    assert message(project.workdir, known) == ("python lint .",)
    assert message(project.workdir, FIRST) == ("python format .",)


def test_a_file_in_the_notes_tree_that_is_no_note_is_not_a_pass(
    origin: Path,
) -> None:
    project = local(origin, "project")
    _ = notes.record(project, ((FIRST, "python lint ."),))
    blob = git(project.workdir, "rev-parse", f"{notes.REF}:{FIRST}").strip()
    entries = f"100644 blob {blob}\t{FIRST}\n100644 blob {blob}\tREADME\n"
    made = fed(project.workdir, entries, "mktree").strip()
    commit = git(project.workdir, *IDENTITY, "commit-tree", "-m", "x", made)
    _ = git(project.workdir, "update-ref", notes.REF, commit.strip())
    assert notes.lookup(project) == (FIRST,)
    assert listed(project.workdir)[1::2] == (FIRST,)


def test_notes_commits_carry_the_standards_identity(origin: Path) -> None:
    project = clone(origin, "project")
    _ = notes.record(project, ((FIRST, "python lint ."),))
    author = git(project.workdir, "log", "-1", "--format=%an <%ae>", notes.REF)
    assert author.strip() == "standards <checks@standards.invalid>"
    committer = git(
        project.workdir, "log", "-1", "--format=%cn <%ce>", notes.REF
    )
    assert committer == author


def test_a_project_without_origin_keeps_its_notes_local(origin: Path) -> None:
    project = local(origin, "local")
    _ = notes.record(project, ((FIRST, "python lint ."),))
    assert not notes.has_origin(project)
    assert notes.fetch(project) is None
    assert notes.push(project) is None
    assert notes.lookup(project) == (FIRST,)


def test_only_the_remote_named_origin_is_the_origin(origin: Path) -> None:
    project = local(origin, "project")
    _ = git(project.workdir, "remote", "add", "upstream", str(origin))
    assert not notes.has_origin(project)
    _ = git(project.workdir, "remote", "add", "origin", str(origin))
    assert notes.has_origin(project)


def test_fetching_from_an_origin_without_notes_fails(origin: Path) -> None:
    project = clone(origin, "project")
    failed = notes.fetch(project)
    assert failed is not None
    assert failed.operation == "git fetch"
    assert "couldn't find remote ref refs/notes/checks" in failed.diagnostic
    assert notes.lookup(project) == ()


def test_an_origin_without_notes_is_accepted_when_asked(origin: Path) -> None:
    project = clone(origin, "project")
    assert notes.fetch(project, absent_ok=True) is None
    assert notes.lookup(project) == ()


def test_a_failed_fetch_keeps_the_diagnostic_of_git(origin: Path) -> None:
    project = local(origin, "project")
    missing = origin.parent / "missing.git"
    _ = git(project.workdir, "remote", "add", "origin", str(missing))
    for absent_ok in (False, True):
        failed = notes.fetch(project, absent_ok=absent_ok)
        assert failed is not None
        assert failed.operation == "git fetch"
        assert "does not appear to be a git repository" in failed.diagnostic
        assert failed.diagnostic == failed.diagnostic.strip()


def test_a_failed_merge_is_named_with_its_diagnostic(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, ((FIRST, "python lint ."),))
    assert notes.push(first) is None
    _ = (Path(second.workdir) / "file").write_text("x")
    blob = git(second.workdir, "hash-object", "-w", "file").strip()
    _ = git(second.workdir, "update-ref", notes.REF, blob)
    failed = notes.fetch(second, absent_ok=True)
    assert failed is not None
    assert failed.operation == "git notes merge"
    assert failed.diagnostic.startswith("fatal: ")


def test_a_diagnostic_never_shows_the_credential_of_a_url() -> None:
    told = (
        "fatal: unable to access 'https://bot:s3cret@example.invalid/a.git/'\n"
    )
    assert notes.redacted(told) == (
        "fatal: unable to access 'https://example.invalid/a.git/'"
    )
    plain = (
        "fatal: '/tmp/a@b/missing.git' does not appear to be a git repository"
    )
    assert notes.redacted(plain) == plain


def test_a_pushed_pass_is_fetched_by_another_clone(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, ((FIRST, "python lint ."),))
    assert notes.push(first) is None
    assert notes.lookup(second) == ()
    assert notes.fetch(second) is None
    assert notes.lookup(second) == (FIRST,)
    assert listed(origin) == listed(first.workdir)


def test_a_pass_the_bash_gate_pushed_is_fetched_here(origin: Path) -> None:
    bash, here = clone(origin, "bash"), clone(origin, "here")
    bash_record(bash.workdir, FIRST, "python lint .")
    _ = git(bash.workdir, "push", "-q", "origin", notes.REF)
    _ = notes.record(here, ((SECOND, "python format ."),))
    assert notes.fetch(here) is None
    assert notes.lookup(here) == (FIRST, SECOND)
    assert notes.push(here) is None
    assert listed(origin)[1::2] == (FIRST, SECOND)


def test_notes_are_kept_from_a_subfolder_and_a_linked_worktree(
    origin: Path,
) -> None:
    project = clone(origin, "project")
    folder = Path(project.workdir) / "packages/core"
    folder.mkdir(parents=True)
    _ = git(
        project.workdir, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "x"
    )
    linked = origin.parent / "linked"
    _ = git(project.workdir, "worktree", "add", "-q", str(linked))
    assert notes.record(opened(folder), ((FIRST, "python lint ."),)) == (FIRST,)
    assert notes.push(opened(linked)) is None
    assert notes.lookup(opened(linked)) == (FIRST,)
    assert listed(origin)[1::2] == (FIRST,)
    assert notes.fetch(opened(folder)) is None


def test_a_push_behind_origin_merges_and_retries(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, ((FIRST, "python lint ."),))
    _ = notes.record(second, ((SECOND, "python format ."),))
    assert notes.push(first) is None
    assert notes.push(second) is None
    assert notes.lookup(opened(origin)) == (FIRST, SECOND)
    assert notes.lookup(second) == (FIRST, SECOND)


def test_notes_recorded_at_once_under_one_key_merge_by_union(
    origin: Path,
) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    _ = notes.record(first, ((FIRST, "rust lint b"), (SECOND, "same")))
    _ = notes.record(second, ((FIRST, "rust lint a"), (SECOND, "same")))
    _ = notes.record(second, ((THIRD, "only here"),))
    assert notes.push(first) is None
    assert notes.push(second) is None
    assert message(origin, FIRST) == ("rust lint a", "rust lint b")
    assert message(origin, SECOND) == ("same",)
    assert notes.fetch(first) is None
    assert message(first.workdir, FIRST) == ("rust lint a", "rust lint b")
    assert notes.lookup(first) == (FIRST, SECOND, THIRD)
    assert tree(first.workdir) == tree(origin)


def test_a_rejected_push_is_retried_twice(origin: Path) -> None:
    hook(origin, notes.PUSH_ATTEMPTS - 1)
    project = clone(origin, "project")
    _ = notes.record(project, ((FIRST, "python lint ."),))
    assert notes.push(project) is None
    assert attempts(origin) == notes.PUSH_ATTEMPTS
    assert notes.lookup(opened(origin)) == (FIRST,)


def test_a_push_origin_keeps_rejecting_fails_after_three_attempts(
    origin: Path,
) -> None:
    hook(origin, ALWAYS)
    project = clone(origin, "project")
    _ = notes.record(project, ((FIRST, "python lint ."),))
    failed = notes.push(project)
    assert failed is not None
    assert failed.operation == "git push"
    assert "pre-receive hook declined" in failed.diagnostic
    assert (notes.PUSH_ATTEMPTS, attempts(origin)) == (3, 3)
    assert notes.lookup(opened(origin)) == ()


def test_a_push_that_lands_is_not_repeated(origin: Path) -> None:
    hook(origin, 0)
    project = clone(origin, "project")
    _ = notes.record(project, ((FIRST, "python lint ."),))
    assert notes.push(project) is None
    assert attempts(origin) == 1


def test_the_command_dispatches_to_each_operation(origin: Path) -> None:
    project = clone(origin, "project").workdir
    kept = Reply(Outcome(FrozenList((FIRST,))))
    assert notes.run(("record", FIRST, "python lint ."), project) == kept
    assert notes.run(("lookup",), project) == kept
    assert notes.run(("lookup", "--strict"), project) == kept
    assert notes.run(("push",), project) == Reply()
    assert notes.run(("fetch",), project) == Reply()
    assert notes.run(("fetch", "--if-present"), project) == Reply()
    assert message(origin, FIRST) == ("python lint .",)
    unknown = notes.run(("move",), project)
    assert unknown == Reply(
        Outcome(
            FrozenList((
                (
                    "unknown notes command move; fix: use `lookup`, `record`,"
                    " `fetch` or `push`"
                ),
            )),
            2,
        )
    )
    first_line, *_ = unknown.outcome.lines
    assert_names_the_fix(first_line)


def test_a_key_without_its_message_is_refused(origin: Path) -> None:
    project = clone(origin, "project").workdir
    with pytest.raises(ValueError, match="zip"):
        _ = notes.run(("record", FIRST, "python lint .", SECOND), project)


def test_the_command_outside_a_repository_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    outside = str(tmp_path)
    assert repository(outside) is None
    assert notes.run(("lookup",), outside) == Reply()
    assert notes.run(("lookup", "--strict"), outside) == FAILED
    assert notes.run(("record", FIRST, "python lint ."), outside) == Reply()
    assert notes.run(("fetch",), outside) == Reply()
    assert notes.run(("fetch", "--if-present"), outside) == Reply()
    assert notes.run(("push",), outside) == Reply()


def test_a_failed_fetch_and_push_fail_the_command_quietly(origin: Path) -> None:
    project = clone(origin, "project")
    assert notes.run(("fetch",), project.workdir) == FAILED
    assert notes.run(("fetch", "--if-present"), project.workdir) == Reply()
    hook(origin, ALWAYS)
    _ = notes.record(project, ((FIRST, "python lint ."),))
    assert notes.run(("push",), project.workdir) == FAILED


def test_the_command_tells_why_recorded_passes_could_not_be_fetched(
    origin: Path,
) -> None:
    project = local(origin, "project")
    missing = origin.parent / "missing.git"
    _ = git(project.workdir, "remote", "add", "origin", str(missing))
    assert notes.run(("fetch",), project.workdir) == FAILED
    reply = notes.run(("fetch", "--if-present"), project.workdir)
    assert reply.outcome == Outcome(status=1)
    told = f"git fetch failed: fatal: '{missing}' does not appear to be"
    assert reply.diagnostic.startswith(told)
    assert reply.diagnostic.endswith("and the repository exists.\n")
