from dataclasses import replace
from pathlib import Path

import pygit2
import pytest
from ordered.types import FrozenList, FrozenOrderedDict
from standards_python.gates import python as python_gate
from standards_rust.gates import rust as rust_gate
from standards_testkit.fixes import assert_names_the_fix
from standards_testkit.helpers import STANDARDS, entry
from standards_testkit.worktrees import repository, tracked, write

from checks.base.git_index import project_ignored
from checks.base.values import Outcome, Verdict, required
from checks.gates.shared import (
    accepted,
    docs,
    duplication,
    exceptions,
    listed,
    mode,
    parts,
    stopping,
    unchanged,
    volume,
    workflow,
)
from checks.plan.declaration import Command, Context
from checks.plan.units import pins_of
from checks.plan.verdicts import FAILED, StoppedError, settled
from checks.runtime.git import worktree
from tests.texts import KINDS
lazy from checks.plan.declaration import Unit

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
SCRIPT = "#!/usr/bin/env python3\nprint(1)\n"
WORKFLOW = ".github/workflows/ci.yml"
UVX = """\
#!/bin/sh
printf '%s\n' "$*" >&2
case "$*" in
*--version) exit "${FETCH_STATUS:-0}" ;;
esac
printf '%s' "$ERRORS"
exit "${LINT_STATUS:-0}"
"""
UNQUOTED = (
    '{"message":"shellcheck reported issue in this script: SC2086:info:1:6:'
    ' Double quote to prevent globbing","filepath":".github/workflows/ci.yml",'
    '"line":6,"column":9,"kind":"shellcheck"}\n'
)
GLOSSARY = """\
# Glossary

**Gate**: the checks a tier runs.
_Avoid_: pipeline
"""
PASSED = "All checks passed\n"
PROBE = "ab12"
NOTHING_ADDED = ""
TAG = f"[DEBUG-{PROBE}]"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return repository(tmp_path, monkeypatch)


def context(project: Path, logs: Path | None = None) -> Context:
    beside = project.parent / "logs"
    kept = logs or (
        beside if beside.is_dir() else project.parent.parent / "logs"
    )
    return Context(
        str(project), str(STANDARDS), PINS, worktree(str(project)), str(kept)
    )


def ran(unit: Unit, given: Context) -> Verdict:
    match unit.run:
        case Command():
            raise AssertionError(unit.check)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, FrozenList())


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def tool(given: Context, unit: Unit) -> str | None:
    assert unit.version is not None
    return unit.version(given)


def test_the_glob_filter_lists_project_paths_as_a_case_pattern_does(
    root: Path,
) -> None:
    write(
        root,
        {
            "part/.github/workflows/ci.yml": "",
            "part/.github/workflows/deep/release.yaml": "",
            "part/.github/workflows/notes.md": "",
            "part/.github/dependabot.yml": "",
            ".github/workflows/outside.yml": "",
        },
    )
    taken = worktree(str(root / "part"))
    globs = (".github/workflows/*.yml", ".github/workflows/*.yaml")
    assert listed(taken, globs) == (
        ".github/workflows/ci.yml",
        ".github/workflows/deep/release.yaml",
    )
    assert listed(taken, ()) == ()
    assert listed(None, globs) == ()


def test_the_ignored_files_of_a_project_are_named_from_its_folder(
    root: Path,
) -> None:
    write(root, {"part/kept.log": "", "other/kept.log": "", "top.log": ""})
    tracked(root)
    write(root, {".gitignore": "*.log\n"})
    whole = worktree(str(root))
    part = worktree(str(root / "part"))
    assert whole is not None
    assert part is not None
    assert project_ignored(whole) == (
        "other/kept.log",
        "part/kept.log",
        "top.log",
    )
    assert project_ignored(part) == ("kept.log",)


def test_exceptions_passes_a_project_that_keeps_the_policy(
    tmp_path: Path,
) -> None:
    given = context(STANDARDS / "python/ordered", tmp_path)
    unit = exceptions(python_gate.STANDARD_POLICY, KINDS)
    assert (unit.check, unit.tier, unit.last, unit.scope) == (
        "exceptions",
        "commit",
        "release",
        "project",
    )
    assert (unit.tools, unit.version, unit.paths) == ((), None, ())
    assert ran(unit, given) == Verdict("passed")
    assert log(given, "exceptions") == PASSED


def test_exceptions_reports_a_tracked_file_git_ignores(root: Path) -> None:
    write(root, {"part/kept.log": "", "other/kept.log": ""})
    tracked(root)
    write(root, {".gitignore": "*.log\n"})
    given = context(root / "part")
    assert ran(exceptions(rust_gate.STANDARD_POLICY, KINDS), given) == Verdict(
        "failed"
    )
    finding, summary = log(given, "exceptions").splitlines()
    assert finding.startswith("kept.log: git ignores this tracked file")
    assert_names_the_fix(finding)
    assert summary == "Found 1 issues"


def test_exceptions_reads_the_sources_and_the_exceptions_of_the_project(
    root: Path,
) -> None:
    write(
        root,
        {
            "app.py": f"VALUE = 1  # {TAG}\n",
            "exceptions.toml": entry("gone.py", "comment"),
        },
    )
    given = context(root)
    assert (
        ran(exceptions(python_gate.STANDARD_POLICY, KINDS), given).status
        == "failed"
    )
    found = log(given, "exceptions")
    assert "app.py:1: " in found
    assert "exceptions.toml (gone.py, comment)" in found


def test_exceptions_reports_a_file_it_cannot_decode(root: Path) -> None:
    write(root, {"pyproject.toml": "[tool\n"})
    given = context(root)
    assert ran(
        exceptions(python_gate.STANDARD_POLICY, KINDS), given
    ) == Verdict("failed")
    (line,) = log(given, "exceptions").splitlines()
    assert line.startswith("exceptions: ")


def test_exceptions_reports_a_source_that_is_not_utf8(root: Path) -> None:
    _ = (root / "app.py").write_bytes(b'VALUE = "\xe9"\n')
    given = context(root)
    assert ran(
        exceptions(python_gate.STANDARD_POLICY, KINDS), given
    ) == Verdict("failed")
    (line,) = log(given, "exceptions").splitlines()
    assert line.startswith("exceptions: app.py is not UTF-8: ")


def test_exceptions_runs_out_of_git(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    write(tmp_path / "work", {"app.rs": f"const VALUE: u8 = 1; // {TAG}\n"})
    given = replace(context(tmp_path / "work"), snapshot=None)
    assert ran(exceptions(rust_gate.STANDARD_POLICY, KINDS), given) == Verdict(
        "passed"
    )
    assert log(given, "exceptions") == PASSED


def test_a_project_without_workflows_skips_the_workflows_unit(
    root: Path,
) -> None:
    write(root, {".github/dependabot.yml": ""})
    unit = workflow(context(root))
    assert unit.run == Verdict("skipped", "no workflows in .github/workflows")
    assert (unit.check, unit.tier, unit.scope) == (
        "workflows",
        "commit",
        "project",
    )
    assert unit.tools == ("ACTIONLINT", "SHELLCHECK")
    assert unit.paths == (
        ".github/**",
        "action.yml",
        "action.yaml",
        "exceptions.toml",
    )
    assert unit.version is None


@pytest.fixture
def uvx(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tools = root.parent / "bin"
    write(tools, {"uvx": UVX})
    (tools / "uvx").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("ERRORS", "")
    write(root, {WORKFLOW: "on: push\n"})
    return root


def test_workflows_runs_the_pinned_actionlint_over_the_workflows(
    uvx: Path,
) -> None:
    given = context(uvx)
    assert ran(workflow(given), given) == Verdict("passed")
    actionlint = required(PINS, "ACTIONLINT")
    shellcheck = required(PINS, "SHELLCHECK")
    config = Path(given.logs, "actionlint.yaml")
    assert not config.read_bytes()
    linted = (
        f"-q --from actionlint-py=={actionlint} --with"
        f" shellcheck-py=={shellcheck} actionlint -config-file"
        f" {config.as_posix()} -shellcheck=shellcheck -pyflakes= -format"
        " {{range $err := .}}{{json $err}}\\n{{end}}"
        f" {WORKFLOW}"
    )
    assert log(given, "workflows").splitlines() == [
        f"-q --from actionlint-py=={actionlint} actionlint --version",
        f"-q --from shellcheck-py=={shellcheck} shellcheck --version",
        linted,
        "All checks passed",
    ]


def test_workflows_reports_what_actionlint_found(
    uvx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERRORS", UNQUOTED)
    monkeypatch.setenv("LINT_STATUS", "1")
    given = context(uvx)
    assert ran(workflow(given), given).status == "failed"
    *_, finding, summary = log(given, "workflows").splitlines()
    assert finding.startswith(f"{WORKFLOW}:6:9: ")
    assert "[workflows/shellcheck/SC2086]" in finding
    assert summary == "Found 1 issues"


def test_workflows_passes_a_finding_the_project_excepts(
    uvx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERRORS", UNQUOTED)
    monkeypatch.setenv("LINT_STATUS", "1")
    write(
        uvx, {"exceptions.toml": entry(WORKFLOW, "workflows/shellcheck/SC2086")}
    )
    given = context(uvx)
    assert ran(workflow(given), given) == Verdict("passed")


@pytest.mark.parametrize(
    ("status", "errors"), [("1", ""), ("2", ""), ("2", UNQUOTED)]
)
def test_workflows_fails_when_actionlint_fails_without_findings(
    uvx: Path, monkeypatch: pytest.MonkeyPatch, status: str, errors: str
) -> None:
    monkeypatch.setenv("ERRORS", errors)
    monkeypatch.setenv("LINT_STATUS", status)
    given = context(uvx)
    assert ran(workflow(given), given) == Verdict("failed")
    assert "All checks passed" not in log(given, "workflows")
    assert "Found" not in log(given, "workflows")


def test_workflows_reports_invalid_actionlint_output(
    uvx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ERRORS", "not json\n")
    given = context(uvx)
    assert ran(workflow(given), given) == Verdict("failed")
    *_, last = log(given, "workflows").splitlines()
    assert last.startswith("workflows: ")


def test_workflows_fails_naming_the_tool_it_could_not_fetch(
    uvx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FETCH_STATUS", "1")
    given = context(uvx)
    pin = required(PINS, "ACTIONLINT")
    source = f"https://pypi.org/project/actionlint-py/{pin}/"
    assert ran(workflow(given), given) == Verdict(
        "failed", f"actionlint {pin} not fetched from {source}"
    )
    assert len(log(given, "workflows").splitlines()) == 1


def test_workflows_is_skipped_on_a_machine_without_uvx(
    uvx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(uvx / "nowhere"))
    given = context(uvx)
    assert ran(workflow(given), given) == Verdict(
        "skipped", "uvx not installed", "install uvx"
    )
    assert "uvx" in log(given, "workflows")


def test_doc_links_reports_a_link_to_no_project_path(root: Path) -> None:
    write(
        root,
        {
            "README.md": (
                "[a](docs/other.md#title) [b](docs/other.md#nope) [c](gone.md)\n"
            ),
            "docs/other.md": "# Title\n",
        },
    )
    given = context(root)
    unit = docs("doc-links", given)
    assert (unit.check, unit.tier, unit.scope) == (
        "doc-links",
        "commit",
        "project",
    )
    assert (unit.tools, unit.paths) == ((), ())
    assert tool(given, unit) == NOTHING_ADDED
    assert ran(unit, given) == Verdict("failed")
    assert log(given, "doc-links").splitlines() == [
        "README.md: docs/other.md#nope; fix: use an existing heading anchor",
        "README.md: gone.md; fix: link to an existing project path",
        "Found 2 issues",
    ]


def test_doc_links_checks_the_documents_of_a_project_in_a_subfolder(
    root: Path,
) -> None:
    write(
        root,
        {
            "README.md": "[gone](gone.md)\n",
            "part/README.md": "[up](../README.md) [gone](gone.md)\n",
        },
    )
    given = context(root / "part")
    unit = docs("doc-links", given)
    assert ran(unit, given) == Verdict("failed")
    assert log(given, "doc-links").splitlines() == [
        "README.md: gone.md; fix: link to an existing project path",
        "Found 1 issues",
    ]
    key = tool(given, unit)
    assert key is not None
    prefix, _, listing = key.partition(":")
    assert prefix == "part/"
    assert len(listing) == len("0" * 64)
    write(root, {"README.md": "changed\n"})
    assert tool(context(root / "part"), unit) != key
    assert tool(context(root / "part"), docs("glossary", given)) != key


def test_doc_links_reports_markdown_outside_the_declared_places(
    root: Path,
) -> None:
    write(
        root,
        {
            "README.md": "Root.\n",
            "NOTES.md": "Left behind.\n",
            "docs/guide.md": "Guide.\n",
            "part/README.md": "Part.\n",
            "part/SUMMARY.md": "Left behind.\n",
            "other/README.md": "Not a part.\n",
            "checks.toml": '[[part]]\nlanguage = "python"\npath = "part"\n',
        },
    )
    given = context(root)
    assert ran(docs("doc-links", given), given) == Verdict("failed")
    fix = "fix: move it into `docs/` or an allowed root file, or delete it"
    assert log(given, "doc-links").splitlines() == [
        f"NOTES.md: Markdown outside `docs/` and the root files; {fix}",
        f"other/README.md: Markdown outside `docs/` and the root files; {fix}",
        f"part/SUMMARY.md: Markdown outside `docs/` and the root files; {fix}",
        "Found 3 issues",
    ]


def test_doc_links_reads_the_places_from_the_docs_table(root: Path) -> None:
    write(
        root,
        {
            "README.md": "Root.\n",
            "NOTES.md": "Kept.\n",
            "GLOSSARY.md": "Not listed.\n",
            "guide/intro.md": "Intro.\n",
            "docs/old.md": "No longer the folder.\n",
            "checks.toml": '[docs]\nfolder = "guide"\nfiles = ["NOTES.md"]\n',
        },
    )
    given = context(root)
    assert ran(docs("doc-links", given), given) == Verdict("failed")
    fix = "fix: move it into `guide/` or an allowed root file, or delete it"
    assert log(given, "doc-links").splitlines() == [
        f"GLOSSARY.md: Markdown outside `guide/` and the root files; {fix}",
        f"docs/old.md: Markdown outside `guide/` and the root files; {fix}",
        "Found 2 issues",
    ]


def test_doc_links_reports_a_malformed_docs_table(root: Path) -> None:
    write(
        root,
        {
            "README.md": "Root.\n",
            "checks.toml": '[docs]\nfolder = "../up"\nfiles = "README.md"\nextra = 1\n',
        },
    )
    given = context(root)
    assert ran(docs("doc-links", given), given) == Verdict("failed")
    assert log(given, "doc-links").splitlines() == [
        (
            "checks.toml: [docs] has unknown keys: extra; fix: remove them,"
            " keeping `folder` and `files`"
        ),
        (
            "checks.toml: [docs] `folder` is not a relative folder; fix: name"
            ' one folder from the root, such as `folder = "docs"`'
        ),
        (
            "checks.toml: [docs] `files` must be a list of relative paths;"
            " fix: list Markdown files from the root, such as"
            ' `files = ["README.md"]`'
        ),
        "Found 3 issues",
    ]


def test_glossary_reports_a_term_the_glossary_avoids(root: Path) -> None:
    write(root, {"GLOSSARY.md": GLOSSARY, "README.md": "Run the pipeline.\n"})
    given = context(root)
    unit = docs("glossary", given)
    assert unit.check == "glossary"
    assert tool(given, unit) == NOTHING_ADDED
    assert ran(unit, given) == Verdict("failed")
    assert log(given, "glossary").splitlines() == [
        'README.md:1: "pipeline"; fix: use "Gate"',
        "Found 1 issues",
    ]
    assert ran(docs("doc-links", given), given) == Verdict("passed")
    assert log(given, "doc-links") == PASSED


def test_the_document_and_mode_units_need_a_git_worktree(
    tmp_path: Path,
) -> None:
    write(tmp_path / "work", {"README.md": "[gone](gone.md)\n"})
    given = replace(context(tmp_path / "work"), snapshot=None)
    skipped = Verdict("skipped", "no Git worktree")
    for unit in (
        docs("doc-links", given),
        docs("glossary", given),
        mode(given),
    ):
        assert unit.run == skipped
        assert tool(given, unit) is None
    within = context(tmp_path / "work")
    for unit in (docs("doc-links", within), mode(within)):
        assert ran(unit, given) == skipped


def test_mode_reports_a_script_that_is_not_executable(root: Path) -> None:
    write(root, {"run.py": SCRIPT, "notes.txt": "#! not a script\n"})
    tracked(root)
    given = context(root)
    unit = mode(given)
    assert (unit.check, unit.tier, unit.scope) == ("mode", "commit", "project")
    assert (unit.tools, unit.paths) == ((), ("exceptions.toml",))
    assert ran(unit, given).status == "failed"
    finding, summary = log(given, "mode").splitlines()
    assert finding.startswith("run.py: starts with `#!/`")
    assert "`chmod +x -- run.py` and" in finding
    assert "`git update-index --chmod=+x -- run.py`" in finding
    assert summary == "Found 1 issues"


def test_mode_passes_rust_inner_attributes_and_executable_scripts(
    root: Path,
) -> None:
    write(root, {"src/lib.rs": "#![no_std]\n", "run.py": SCRIPT})
    (root / "run.py").chmod(0o755)
    tracked(root)
    given = context(root)
    assert ran(mode(given), given) == Verdict("passed")
    assert log(given, "mode") == PASSED


def test_mode_tells_the_index_from_the_worktree(root: Path) -> None:
    write(root, {"run.py": SCRIPT, "part/app.py": ""})
    tracked(root)
    before = context(root / "part")
    (root / "run.py").chmod(0o755)
    given = context(root / "part")
    unit = mode(given)
    assert ran(unit, given).status == "failed"
    finding, _ = log(given, "mode").splitlines()
    assert "chmod +x" not in finding
    assert "`git update-index --chmod=+x -- run.py`" in finding
    assert tool(given, unit) != tool(before, unit)


def test_mode_reports_a_shebang_only_the_worktree_holds(root: Path) -> None:
    write(root, {"run.py": "echo hello\n", "new.py": ""})
    tracked(root)
    write(root, {"run.py": SCRIPT, "untracked.py": SCRIPT})
    given = context(root)
    assert ran(mode(given), given).status == "failed"
    finding, summary = log(given, "mode").splitlines()
    assert finding.startswith("run.py: starts with `#!/`")
    assert "fix: run `chmod +x -- run.py` from" in finding
    assert summary == "Found 1 issues"


def test_mode_reads_no_worktree_mode_where_git_does_not_track_it(
    root: Path,
) -> None:
    write(root, {"run.py": SCRIPT, "later.py": "echo hello\n"})
    (root / "run.py").chmod(0o755)
    tracked(root)
    (root / "run.py").chmod(0o644)
    write(root, {"later.py": SCRIPT})
    given = context(root)
    unit = mode(given)
    assert ran(unit, given).status == "failed"
    tracking = tool(given, unit)
    pygit2.Repository(str(root)).config.set_multivar(
        "core.filemode", "^", "false"
    )
    untracking = context(root)
    assert ran(unit, untracking) == Verdict("passed")
    assert tool(untracking, unit) != tracking
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert (tool(untracking, unit) or "").split(":")[1:] == [empty, "missing"]


def test_mode_passes_a_script_the_repository_excepts(root: Path) -> None:
    write(root, {"run.py": SCRIPT, "part/app.py": ""})
    tracked(root)
    given = context(root / "part")
    unit = mode(given)
    bare = tool(given, unit)
    write(root, {"exceptions.toml": entry("run.py", "mode")})
    excepted = context(root / "part")
    assert ran(unit, excepted) == Verdict("passed")
    assert log(excepted, "mode") == PASSED
    blob = pygit2.hashfile(str(root / "exceptions.toml"))
    key = tool(excepted, unit) or ""
    assert key.endswith(f":{blob}")
    assert key != bare
    write(root, {"exceptions.toml": "[[exception]]\n"})
    assert ran(unit, context(root / "part")).status == "failed"
    *_, finding, summary = log(given, "mode").splitlines()
    assert finding.startswith("run.py: starts with `#!/`")
    assert summary == "Found 1 issues"


def test_mode_reports_exceptions_that_are_not_utf8(root: Path) -> None:
    write(root, {"run.py": SCRIPT, "part/app.py": ""})
    _ = (root / "exceptions.toml").write_bytes(b"# \xe9\n")
    given = context(root / "part")
    assert ran(mode(given), given) == Verdict("failed")
    (line,) = log(given, "mode").splitlines()
    assert line.startswith("mode: exceptions.toml is not UTF-8: ")


def test_duplication_runs_at_release_and_at_commit_against_a_base(
    root: Path,
) -> None:
    given = context(root)
    pin = required(PINS, "JSCPD")
    detector = (
        "npx",
        "-y",
        f"jscpd@{pin}",
        "--config",
        (STANDARDS / "jscpd.json").as_posix(),
        "--format",
        "python",
    )
    whole = duplication(given, "python")
    assert (whole.check, whole.tier, whole.last, whole.scope) == (
        "duplication",
        "release",
        "release",
        "project",
    )
    assert whole.run == Command(FrozenList((*detector, "--silent", ".")))
    assert tool(given, whole) == pin
    based = replace(given, duplication_base="0123abc")
    new = duplication(based, "python")
    assert (new.tier, new.last) == ("commit", "release")
    assert new.run == Command(
        FrozenList((
            *detector,
            "--baseline-from-ref",
            "0123abc",
            "--fail-on-new-clones=0",
            "--no-tips",
            ".",
        ))
    )
    assert tool(based, new) == f"{pin} 0123abc"


def test_volume_counts_the_sources_at_release() -> None:
    unit = volume("py,pyw")
    assert (unit.check, unit.tier, unit.scope) == (
        "volume",
        "release",
        "project",
    )
    assert unit.tools == ("SCC",)
    assert unit.run == Command(
        FrozenList((
            "scc",
            "--exclude-dir",
            ".git,mutants,mutants.out,mutants.out.old,.stryker-tmp",
            "--include-ext",
            "py,pyw",
            "--no-cocomo",
            ".",
        )),
        FrozenOrderedDict(),
    )


def test_a_stopped_step_ends_with_the_verdict_it_stopped_with() -> None:
    @stopping
    def step(found: int | Verdict, *, then: int) -> int:
        return settled(found) + then

    assert step(1, then=2) == 3
    assert step(FAILED, then=2) is FAILED
    assert step.__name__ == "step"


def test_accepted_passes_a_clean_outcome_and_tells_a_failed_one(
    tmp_path: Path,
) -> None:
    given = Context(str(tmp_path), str(STANDARDS), PINS, None, str(tmp_path))
    clean = Outcome(
        FrozenList(("ok",)), writes=FrozenOrderedDict({"o.txt": "x"})
    )
    assert accepted(given, "lint", lambda: clean) == clean
    assert (tmp_path / "o.txt").read_text(encoding="utf-8") == "x"
    with pytest.raises(StoppedError) as stop:
        _ = accepted(given, "lint", lambda: Outcome(FrozenList(("bad",)), 1))
    assert stop.value.verdict == Verdict("failed")
    assert log(given, "lint") == "bad\n"


def test_unchanged_stops_only_on_drift(tmp_path: Path) -> None:
    given = Context(str(tmp_path), str(STANDARDS), PINS, None, str(tmp_path))
    unchanged(given, "api", drift=False)
    assert not (tmp_path / "api.log").exists()
    with pytest.raises(StoppedError) as stop:
        unchanged(given, "api", drift=True)
    assert stop.value.verdict.status == "failed"
    assert "changed" in log(given, "api")


def test_mode_reports_a_shell_script_by_its_suffix_or_its_shebang(
    root: Path,
) -> None:
    shells = {
        "tools/build.sh": "echo built\n",
        "tools/run": "#!/usr/bin/env -S bash -eu\necho ran\n",
        "tools/old": "#!/bin/sh\n",
    }
    write(root, {**shells, "tools/app": SCRIPT, "notes.txt": "see build.sh\n"})
    for name in ("run", "old", "app"):
        (root / "tools" / name).chmod(0o755)
    tracked(root)
    given = context(root)
    assert ran(mode(given), given).status == "failed"
    *findings, summary = log(given, "mode").splitlines()
    fix = (
        "is a shell script; fix: rewrite it in Python, or, if it can't apply,"
        " a `shell-script` exception with its reason"
    )
    assert findings == [f"{path}: {fix}" for path in sorted(shells)]
    assert summary == "Found 3 issues"


def test_mode_passes_a_shell_script_the_repository_excepts(root: Path) -> None:
    write(root, {"tools/build.sh": "echo built\n"})
    write(root, {"exceptions.toml": entry("tools/build.sh", "shell-script")})
    tracked(root)
    given = context(root)
    assert ran(mode(given), given) == Verdict("passed")
    (root / "tools/build.sh").unlink()
    tracked(root)
    stale = context(root)
    assert ran(mode(stale), stale).status == "failed"
    assert "matches no finding" in log(stale, "mode")


def test_mode_reports_yaml_outside_the_places_its_tool_reads_only_yaml(
    root: Path,
) -> None:
    allowed = {
        ".github/workflows/gate.yml": "on: push\n",
        ".github/actions/build/action.yaml": "runs: {}\n",
        "lint/sgconfig.yml": "ruleDirs: [rules]\n",
        "lint/rules/rule.yml": "id: rule\n",
        "lint/tests/rule-test.yml": "id: rule\n",
    }
    found = {"config.yml": "a: 1\n", "deploy/compose.yaml": "b: 2\n"}
    write(root, {**allowed, **found})
    tracked(root)
    given = context(root)
    assert ran(mode(given), given).status == "failed"
    *findings, summary = log(given, "mode").splitlines()
    fix = (
        "is YAML; fix: rewrite it as TOML, or, if its tool reads only YAML,"
        " a `yaml-config` exception with its reason"
    )
    assert findings == [f"{path}: {fix}" for path in found]
    assert summary == "Found 2 issues"


def test_mode_passes_yaml_the_repository_excepts(root: Path) -> None:
    write(root, {"compose.yaml": "services: {}\n"})
    write(root, {"exceptions.toml": entry("compose.yaml", "yaml-config")})
    tracked(root)
    given = context(root)
    assert ran(mode(given), given) == Verdict("passed")
    (root / "compose.yaml").unlink()
    tracked(root)
    stale = context(root)
    assert ran(mode(stale), stale).status == "failed"
    assert "matches no finding" in log(stale, "mode")


ACTION = ".github/actions/build/action.yml"
SCRIPTED = """\
runs:
  using: composite
  steps:
    - shell: bash
      run: |
        for part in a b; do
          make "$part"
        done
    - shell: python
      run: print(1)
"""


def test_workflows_checks_the_steps_of_an_action_without_actionlint(
    uvx: Path,
) -> None:
    (uvx / WORKFLOW).unlink()
    write(uvx, {ACTION: SCRIPTED})
    given = context(uvx)
    assert ran(workflow(given), given).status == "failed"
    first, second, summary = log(given, "workflows").splitlines()
    assert first.startswith(f"{ACTION}: step 1 uses `for`, `;` [workflows/run]")
    assert second.startswith(f"{ACTION}: step 2 uses `shell: python`")
    assert summary == "Found 2 issues"
    write(uvx, {"exceptions.toml": entry(ACTION, "workflows/run")})
    excepted = context(uvx)
    assert ran(workflow(excepted), excepted) == Verdict("passed")


PARTS = """\
[[part]]
language = "python"
path = "app"

[[part]]
language = "rust"
path = "crates/core"

[[part]]
language = "python"
path = "."
checks = ["mode"]
"""
SOURCES = FrozenOrderedDict({
    "app/main.py": "",
    "crates/core/src/lib.rs": "",
    "crates/core/Cargo.toml": "",
    "tools/run.py": "",
    "crates/web/index.ts": "",
    "README.md": "",
})


def test_parts_reports_source_that_no_full_part_of_its_language_holds(
    root: Path,
) -> None:
    write(root, {**SOURCES, "checks.toml": PARTS})
    tracked(root)
    given = context(root)
    unit = parts(given)
    assert (unit.check, unit.tier, unit.scope) == ("parts", "commit", "project")
    assert unit.paths == ("exceptions.toml", "checks.toml")
    assert ran(unit, given).status == "failed"
    web, run, summary = log(given, "parts").splitlines()
    assert web.startswith("crates/web/index.ts: is typescript source that no")
    assert run.startswith("tools/run.py: is python source that no")
    assert "fix: declare a part of that language" in run
    assert summary == "Found 2 issues"


def test_parts_passes_source_the_repository_excepts_and_flags_stale_entries(
    root: Path,
) -> None:
    excepted = entry("tools/run.py", "parts") + entry("crates/web/*", "parts")
    write(root, {**SOURCES, "checks.toml": PARTS, "exceptions.toml": excepted})
    tracked(root)
    given = context(root)
    assert ran(parts(given), given) == Verdict("passed")
    assert log(given, "parts") == PASSED
    write(root, {"exceptions.toml": excepted + entry("app/main.py", "parts")})
    (root.parent / "stale").mkdir()
    stale = context(root, root.parent / "stale")
    assert ran(parts(stale), stale).status == "failed"
    finding, _ = log(stale, "parts").splitlines()
    assert finding.startswith(
        "exceptions.toml (app/main.py, parts): matches no"
    )


def test_parts_passes_a_project_that_declares_no_parts(root: Path) -> None:
    write(root, SOURCES)
    tracked(root)
    given = context(root)
    assert ran(parts(given), given) == Verdict("passed")
    assert log(given, "parts") == "No parts declared\n"


def test_parts_fails_on_a_part_it_cannot_read(root: Path) -> None:
    write(root, {"checks.toml": '[[part]]\nlanguage = "cobol"\npath = "."\n'})
    tracked(root)
    given = context(root)
    assert ran(parts(given), given) == Verdict("failed")
    problem, _ = log(given, "parts").splitlines()
    assert "has no known language" in problem
    write(root, {"checks.toml": PARTS})
    _ = (root / "exceptions.toml").write_bytes(b"\xff")
    (root.parent / "broken").mkdir()
    broken = context(root, root.parent / "broken")
    assert ran(parts(broken), broken) == Verdict("failed")
    assert log(broken, "parts").startswith("parts: ")


def test_parts_keys_the_tracked_paths(root: Path) -> None:
    write(root, {**SOURCES, "checks.toml": PARTS})
    tracked(root)
    before = context(root)
    unit = parts(before)
    write(root, {"tools/more.py": ""})
    tracked(root)
    after = context(root)
    assert tool(after, unit) != tool(before, unit)
    assert tool(context(root), unit) == tool(after, unit)
    bare = replace(after, snapshot=None)
    assert parts(bare).run == Verdict("skipped", "no Git worktree")
    assert tool(bare, unit) is None
    assert ran(unit, bare) == Verdict("skipped", "no Git worktree")
