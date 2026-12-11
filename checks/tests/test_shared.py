from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pygit2
import pytest
from standards_testkit.check_keys import changed_keys
from standards_testkit.helpers import (
    NO_REPOSITORY,
    PINS,
    STANDARDS,
    entry,
    load_command_checks,
    ok,
)
from standards_testkit.keyed import NO_COMMAND_CHECKS, labelled
from standards_testkit.planned import facts
from standards_testkit.shells import context, faked, log, printed
from standards_testkit.verdicts import ran
from standards_testkit.worktrees import repository, tracked, write
from std.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from std.result import Err, Ok
from std.schema import Malformed

from checks.base.exceptions import EXCEPTIONS
from checks.base.git_index import File, listed, project_ignored
from checks.base.values import Failed, Outcome, Passed, Reason, Skipped, Verdict
from checks.languages.shared import (
    accepted,
    duplication,
    repository_checks,
    volume,
    workflow,
)
from checks.plan.declaration import (
    Command,
    Context,
    Finished,
    Invocation,
    UnreadableError,
)
from checks.plan.digests import digest, read_by_globs
from checks.plan.keys import claimed, keys
from checks.plan.selection import (
    Passes,
    Project,
    Scoped,
    Selection,
    chosen_checks,
    plan,
)
from checks.plan.verdicts import NOT_STARTED
from checks.runtime.git import worktree
lazy from checks.plan.command_checks import CommandChecks
lazy from checks.plan.declaration import Check

SCRIPT: Final = "#!/usr/bin/env python3\nprint(1)\n"
WORKFLOW: Final = ".github/workflows/ci.yml"
UNQUOTED: Final = (
    '{"message":"shellcheck reported issue in this script: SC2086:info:1:6:'
    ' Double quote to prevent globbing","filepath":".github/workflows/ci.yml",'
    '"line":6,"column":9,"kind":"shellcheck"}\n'
)
GLOSSARY: Final = """\
# Glossary

**Run**: the checks a part runs.
_Avoid_: pipeline
"""
PASSED: Final = "All checks passed\n"
RULES_CONFIG: Final = "ruleDirs:\n  - rules\ntestConfigs:\n  - testDir: tests\n"
APPLIED: Final = '[[check]]\nname = "applied"\ncommand = ["true"]\n'


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return repository(tmp_path)


def unpoliced(_context: Context, **_: Sequence[str]) -> Verdict:
    return Verdict(status=Passed())


def repository_check(name: str, given: Context) -> Check:
    return next(
        check
        for check in repository_checks(
            given, policy=unpoliced, scan=unscanned, rules=()
        )
        if check.name == name
    )


def unscanned(_context: Context, **_: Sequence[str]) -> Verdict:
    return Verdict(status=Passed())


def test_the_core_lists_the_repository_checks_after_the_policy(
    tmp_path: Path,
) -> None:
    declared = repository_checks(
        context(tmp_path), policy=unpoliced, scan=unscanned, rules=()
    )
    assert FrozenList(check.name for check in declared) == (
        "exceptions",
        "rules",
        "workflows",
        "doc-links",
        "glossary",
        "markdown",
        "mode",
        "parts",
    )
    first, scan, *_ = declared
    assert first == Check(name="exceptions", scope="project", run=unpoliced)
    assert scan == Check(
        name="rules",
        scope="project",
        run=unscanned,
        tools=FrozenList(("AST_GREP",)),
        paths=FrozenList(("exceptions.toml", "checks.toml")),
    )
    assert all(check.scope == "project" for check in declared)


def tool(given: Context, check: Check) -> str | None:
    assert check.version is not None
    return check.version(given)


def read(given: Context, check: Check) -> str | None:
    assert check.inputs is not None
    return check.inputs(given)


def test_the_glob_filter_lists_project_paths_as_a_case_pattern_does(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "part/.github/workflows/ci.yml": "",
            "part/.github/workflows/deep/release.yaml": "",
            "part/.github/workflows/notes.md": "",
            "part/.github/dependabot.yml": "",
            ".github/workflows/outside.yml": "",
        }),
    )
    taken = worktree(str(root / "part"))
    globs = (".github/workflows/*.yml", ".github/workflows/*.yaml")
    assert listed(taken, globs=globs) == (
        ".github/workflows/ci.yml",
        ".github/workflows/deep/release.yaml",
    )
    assert listed(taken, globs=()) == ()
    assert listed(NO_REPOSITORY, globs=globs) == ()


def test_the_ignored_files_of_a_project_are_named_from_its_folder(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "part/kept.log": "",
            "other/kept.log": "",
            "top.log": "",
        }),
    )
    tracked(root)
    write(root, files=FrozenOrderedDict({".gitignore": "*.log\n"}))
    whole = ok(worktree(str(root)))
    part = ok(worktree(str(root / "part")))
    assert project_ignored(whole) == (
        "other/kept.log",
        "part/kept.log",
        "top.log",
    )
    assert project_ignored(part) == ("kept.log",)


def test_a_project_without_workflows_skips_the_workflows_check(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({".github/dependabot.yml": ""}))
    check = workflow(context(root))
    assert check.run == Verdict(
        status=Skipped(reason=Reason(text="no workflows in .github/workflows"))
    )
    assert (check.name, check.scope) == ("workflows", "project")
    assert check.tools == ("ACTIONLINT", "SHELLCHECK")
    assert check.paths == (
        ".github/**",
        "action.yml",
        "action.yaml",
        "exceptions.toml",
    )
    assert check.version is None


@pytest.fixture
def uvx(root: Path) -> Path:
    write(root, files=FrozenOrderedDict({WORKFLOW: "on: push\n"}))
    return root


def uvx_run(
    errors: str, lint: int, fetch: int, invocation: Invocation
) -> Finished:
    _, *arguments, last = invocation.argv
    told = f"{' '.join((*arguments, last))}\n".encode()
    if last == "--version":
        return Finished(status=fetch, stderr=told)
    return Finished(status=lint, stdout=errors.encode(), stderr=told)


def linting(
    root: Path, errors: str = "", lint: int = 0, fetch: int = 0
) -> Context:
    return context(root, tools=faked(partial(uvx_run, errors, lint, fetch)))


def test_workflows_runs_the_pinned_actionlint_over_the_workflows(
    uvx: Path,
) -> None:
    given = linting(uvx)
    assert ran(workflow(given), given=given) == Verdict(status=Passed())
    actionlint = PINS.ACTIONLINT
    shellcheck = PINS.SHELLCHECK
    config = Path(given.logs, "actionlint.yaml")
    assert not config.read_bytes()
    linted = (
        f"-q --from actionlint-py=={actionlint} --with"
        f" shellcheck-py=={shellcheck} actionlint -config-file"
        f" {config.as_posix()} -shellcheck=shellcheck -pyflakes= -format"
        " {{range $err := .}}{{json $err}}\\n{{end}}"
        f" {WORKFLOW}"
    )
    assert log(given, check="workflows").splitlines() == [
        f"-q --from actionlint-py=={actionlint} actionlint --version",
        f"-q --from shellcheck-py=={shellcheck} shellcheck --version",
        linted,
        "All checks passed",
    ]


def test_workflows_reports_what_actionlint_found(uvx: Path) -> None:
    given = linting(uvx, UNQUOTED, 1)
    assert isinstance(ran(workflow(given), given=given).status, Failed)
    *_, finding, summary = log(given, check="workflows").splitlines()
    assert finding.startswith(f"{WORKFLOW}:6:9: ")
    assert "[workflows/shellcheck/SC2086]" in finding
    assert summary == "Found 1 issues"


def test_workflows_passes_a_finding_the_project_excepts(uvx: Path) -> None:
    write(
        uvx,
        files=FrozenOrderedDict({
            "exceptions.toml": entry(
                WORKFLOW, rule="workflows/shellcheck/SC2086"
            )
        }),
    )
    tracked(uvx)
    given = linting(uvx, UNQUOTED, 1)
    assert ran(workflow(given), given=given) == Verdict(status=Passed())


@pytest.mark.parametrize(
    ("status", "errors"), FrozenList(((1, ""), (2, ""), (2, UNQUOTED)))
)
def test_workflows_fails_when_actionlint_fails_without_findings(
    uvx: Path, status: int, errors: str
) -> None:
    given = linting(uvx, errors, status)
    assert ran(workflow(given), given=given) == Verdict(status=Failed())
    assert "All checks passed" not in log(given, check="workflows")
    assert "Found" not in log(given, check="workflows")


def test_workflows_reports_invalid_actionlint_output(uvx: Path) -> None:
    given = linting(uvx, "not json\n")
    assert ran(workflow(given), given=given) == Verdict(status=Failed())
    *_, last = log(given, check="workflows").splitlines()
    assert last.startswith("workflows: ")


def test_workflows_fails_naming_the_tool_it_could_not_fetch(uvx: Path) -> None:
    given = linting(uvx, fetch=1)
    pin = PINS.ACTIONLINT
    source = f"https://pypi.org/project/actionlint-py/{pin}/"
    assert ran(workflow(given), given=given) == Verdict(
        status=Failed(
            reason=Reason(text=f"actionlint {pin} not fetched from {source}")
        )
    )
    assert len(log(given, check="workflows").splitlines()) == 1


def test_workflows_is_skipped_on_a_machine_without_uvx(uvx: Path) -> None:
    given = linting(uvx, fetch=NOT_STARTED)
    assert ran(workflow(given), given=given) == Verdict(
        status=Skipped(
            reason=Reason(text="uvx not installed", fix="install uvx")
        )
    )


def test_doc_links_reports_a_link_to_no_project_path(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "README.md": (
                "[a](docs/other.md#title) [b](docs/other.md#nope) [c](gone.md)\n"
            ),
            "docs/other.md": "# Title\n",
        }),
    )
    given = context(root)
    check = repository_check("doc-links", given)
    assert (check.name, check.scope) == ("doc-links", "project")
    assert (check.tools, check.paths, check.version) == ((), (), None)
    assert ran(check, given=given) == Verdict(status=Failed())
    assert log(given, check="doc-links").splitlines() == [
        "README.md: docs/other.md#nope; fix: use an existing heading anchor",
        "README.md: gone.md; fix: link to an existing project path",
        "Found 2 issues",
    ]


def test_doc_links_checks_the_documents_of_a_project_in_a_subfolder(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "README.md": "[gone](gone.md)\n",
            "part/README.md": "[up](../README.md) [gone](gone.md)\n",
        }),
    )
    given = context(root / "part")
    check = repository_check("doc-links", given)
    assert ran(check, given=given) == Verdict(status=Failed())
    assert log(given, check="doc-links").splitlines() == [
        "README.md: gone.md; fix: link to an existing project path",
        "Found 1 issues",
    ]
    key = read(given, check)
    write(root, files=FrozenOrderedDict({"README.md": "changed\n"}))
    assert read(context(root / "part"), check) == key
    write(
        root,
        files=FrozenOrderedDict({"part/README.md": "[up](../README.md)\n"}),
    )
    assert read(context(root / "part"), check) != key


def test_the_markdown_check_judges_a_part_by_its_own_paths(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "NOTES.md": "Outside the part.\n",
            "part/README.md": "Part.\n",
            "part/docs/guide.md": "Guide.\n",
        }),
    )
    given = context(root / "part")
    assert isinstance(
        ran(repository_check("markdown", given), given=given).status, Failed
    )
    assert log(given, check="markdown").splitlines() == [
        (
            "docs/guide.md: is Markdown, which only AGENTS.md, CLAUDE.md,"
            " README.md, PRINCIPLES.md, GLOSSARY.md may be, besides a"
            " skill's files in .agents/skills/<name>/; fix: put"
            " behaviour in tests, names or types, and research in a research"
            " issue"
        ),
        "Found 1 issues",
    ]


def test_glossary_reports_a_term_the_glossary_avoids(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "GLOSSARY.md": GLOSSARY,
            "README.md": "Start the pipeline.\n",
        }),
    )
    given = context(root)
    check = repository_check("glossary", given)
    assert check.name == "glossary"
    assert ran(check, given=given) == Verdict(status=Failed())
    assert log(given, check="glossary").splitlines() == [
        'README.md:1: "pipeline"; fix: use "Run"',
        "Found 1 issues",
    ]
    assert ran(repository_check("doc-links", given), given=given) == Verdict(
        status=Passed()
    )
    assert log(given, check="doc-links") == PASSED


def test_the_document_and_mode_checks_name_why_they_need_a_git_worktree(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    write(work, files=FrozenOrderedDict({"README.md": "[gone](gone.md)\n"}))
    given = context(work)
    skipped = Verdict(
        status=Skipped(reason=Reason(text=f"no Git repository at {work}"))
    )
    for check in (
        repository_check("doc-links", given),
        repository_check("glossary", given),
        repository_check("mode", given),
    ):
        assert check.run == skipped
        assert read(given, check) is None
    for scanned in (
        repository_check("doc-links", given),
        repository_check("mode", given),
    ):
        assert ran(scanned, given=given) == skipped


def test_mode_reports_a_script_that_is_not_executable(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "run.py": SCRIPT,
            "notes.txt": "#! not a script\n",
        }),
    )
    tracked(root)
    given = context(root)
    check = repository_check("mode", given)
    assert (check.name, check.scope) == ("mode", "project")
    assert (check.tools, check.paths) == ((), ())
    assert isinstance(ran(check, given=given).status, Failed)
    finding, summary = log(given, check="mode").splitlines()
    assert finding.startswith("run.py: starts with `#!/`")
    assert "`chmod +x -- run.py` and" in finding
    assert "`git update-index --chmod=+x -- run.py`" in finding
    assert summary == "Found 1 issues"


def test_mode_passes_rust_inner_attributes_and_executable_scripts(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "src/lib.rs": "#![no_std]\n",
            "run.py": SCRIPT,
        }),
    )
    (root / "run.py").chmod(0o755)
    tracked(root)
    given = context(root)
    assert ran(repository_check("mode", given), given=given) == Verdict(
        status=Passed()
    )
    assert log(given, check="mode") == PASSED


def test_mode_tells_the_index_from_the_worktree(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"run.py": SCRIPT, "part/app.py": ""}))
    tracked(root)
    before = context(root / "part")
    (root / "run.py").chmod(0o755)
    given = context(root / "part")
    check = repository_check("mode", given)
    assert isinstance(ran(check, given=given).status, Failed)
    finding, _ = log(given, check="mode").splitlines()
    assert "chmod +x" not in finding
    assert "`git update-index --chmod=+x -- run.py`" in finding
    assert read(given, check) != read(before, check)


def test_mode_reports_a_shebang_only_the_worktree_holds(root: Path) -> None:
    write(
        root, files=FrozenOrderedDict({"run.py": "echo hello\n", "new.py": ""})
    )
    tracked(root)
    write(
        root,
        files=FrozenOrderedDict({"run.py": SCRIPT, "untracked.py": SCRIPT}),
    )
    given = context(root)
    assert isinstance(
        ran(repository_check("mode", given), given=given).status, Failed
    )
    finding, summary = log(given, check="mode").splitlines()
    assert finding.startswith("run.py: starts with `#!/`")
    assert "fix: run `chmod +x -- run.py` from" in finding
    assert summary == "Found 1 issues"


def test_mode_reads_no_worktree_mode_where_git_does_not_track_it(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({"run.py": SCRIPT, "later.py": "echo hello\n"}),
    )
    (root / "run.py").chmod(0o755)
    tracked(root)
    (root / "run.py").chmod(0o644)
    write(root, files=FrozenOrderedDict({"later.py": SCRIPT}))
    given = context(root)
    check = repository_check("mode", given)
    assert isinstance(ran(check, given=given).status, Failed)
    tracking = read(given, check)
    pygit2.Repository(str(root)).config.set_multivar(
        "core.filemode", "^", "false"
    )
    untracking = context(root)
    assert ran(check, given=untracking) == Verdict(status=Passed())
    assert read(untracking, check) != tracking


def test_mode_passes_a_script_the_repository_excepts(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"run.py": SCRIPT, "part/app.py": ""}))
    tracked(root)
    given = context(root / "part")
    check = repository_check("mode", given)
    bare = read(given, check)
    write(
        root,
        files=FrozenOrderedDict({
            "exceptions.toml": entry("run.py", rule="mode")
        }),
    )
    tracked(root)
    excepted = context(root / "part")
    assert ran(check, given=excepted) == Verdict(status=Passed())
    assert log(excepted, check="mode") == PASSED
    assert read(excepted, check) != bare
    write(root, files=FrozenOrderedDict({"exceptions.toml": "[[exception]]\n"}))
    assert isinstance(ran(check, given=context(root / "part")).status, Failed)
    *_, finding, summary = log(given, check="mode").splitlines()
    assert finding.startswith("run.py: starts with `#!/`")
    assert summary == "Found 1 issues"


def test_mode_reports_exceptions_that_are_not_utf8(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"run.py": SCRIPT, "part/app.py": ""}))
    _ = (root / "exceptions.toml").write_bytes(b"# \xe9\n")
    tracked(root)
    given = context(root / "part")
    with pytest.raises(
        UnreadableError, match=r"^exceptions\.toml is not UTF-8: "
    ):
        _ = ran(repository_check("mode", given), given=given)


def test_duplication_runs_over_the_whole_project(root: Path) -> None:
    given = context(root)
    pin = PINS.JSCPD
    whole = duplication(given, formats="python")
    assert (whole.name, whole.scope) == ("duplication", "project")
    assert whole.run == Command(
        argv=FrozenList((
            "npx",
            "-y",
            f"jscpd@{pin}",
            "--config",
            (STANDARDS / "jscpd.json").as_posix(),
            "--format",
            "python",
            "--silent",
            ".",
        ))
    )
    assert tool(given, whole) == pin


def test_volume_counts_the_sources() -> None:
    check = volume("py,pyw")
    assert (check.name, check.scope) == ("volume", "project")
    assert check.tools == ("SCC",)
    assert check.run == Command(
        argv=FrozenList((
            "scc",
            "--exclude-dir",
            ".git,mutants,mutants.out,mutants.out.old,.stryker-tmp",
            "--include-ext",
            "py,pyw",
            "--no-cocomo",
            ".",
        )),
        env=FrozenOrderedDict(),
    )


def test_accepted_passes_a_clean_outcome_and_tells_a_failed_one(
    tmp_path: Path,
) -> None:
    given = Context(
        project=str(tmp_path),
        standards=str(STANDARDS),
        pins=PINS,
        snapshot=NO_REPOSITORY,
        logs=str(tmp_path),
    )
    clean = Outcome(
        lines=FrozenList(("ok",)), writes=FrozenOrderedDict({"o.txt": "x"})
    )
    assert accepted(given, check="lint", judge=lambda: Ok(value=clean)) == clean
    assert (tmp_path / "o.txt").read_text(encoding="utf-8") == "x"
    assert accepted(
        given,
        check="lint",
        judge=lambda: Ok(value=Outcome(lines=FrozenList(("bad",)), status=1)),
    ) == Verdict(status=Failed())
    assert log(given, check="lint") == "bad\n"


def test_a_malformed_record_fails_the_check_with_its_message(
    tmp_path: Path,
) -> None:
    given = Context(
        project=str(tmp_path),
        standards=str(STANDARDS),
        pins=PINS,
        snapshot=NO_REPOSITORY,
        logs=str(tmp_path),
    )
    assert accepted(
        given,
        check="lint",
        judge=lambda: Err(error=Malformed(message="a.json: bad")),
    ) == Verdict(status=Failed())
    assert log(given, check="lint") == "lint: a.json: bad\n"


def test_mode_reports_a_shell_script_by_its_suffix_or_its_shebang(
    root: Path,
) -> None:
    shells = FrozenOrderedDict({
        "tools/build.sh": "echo built\n",
        "tools/run": "#!/usr/bin/env -S bash -eu\necho ran\n",
        "tools/old": "#!/bin/sh\n",
    })
    write(
        root,
        files=FrozenOrderedDict({
            **shells,
            "tools/app": SCRIPT,
            "notes.txt": "see build.sh\n",
        }),
    )
    for name in ("run", "old", "app"):
        (root / "tools" / name).chmod(0o755)
    tracked(root)
    given = context(root)
    assert isinstance(
        ran(repository_check("mode", given), given=given).status, Failed
    )
    *findings, summary = log(given, check="mode").splitlines()
    fix = (
        "is a shell script; fix: rewrite it in Python, or, if it can't apply,"
        " a `shell-script` exception with its reason"
    )
    assert findings == [f"{path}: {fix}" for path in sorted(shells)]
    assert summary == "Found 3 issues"


def test_mode_passes_a_shell_script_the_repository_excepts(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"tools/build.sh": "echo built\n"}))
    write(
        root,
        files=FrozenOrderedDict({
            "exceptions.toml": entry("tools/build.sh", rule="shell-script")
        }),
    )
    tracked(root)
    given = context(root)
    assert ran(repository_check("mode", given), given=given) == Verdict(
        status=Passed()
    )
    (root / "tools/build.sh").unlink()
    tracked(root)
    stale = context(root)
    assert isinstance(
        ran(repository_check("mode", stale), given=stale).status, Failed
    )
    assert "matches no finding" in log(stale, check="mode")


def test_mode_reports_yaml_outside_the_places_its_tool_reads_only_yaml(
    root: Path,
) -> None:
    allowed = FrozenOrderedDict({
        ".github/workflows/checks.yml": "on: push\n",
        ".github/actions/build/action.yaml": "runs: {}\n",
        "lint/sgconfig.yml": "ruleDirs: [rules]\n",
        "lint/rules/rule.yml": "id: rule\n",
        "lint/tests/rule-test.yml": "id: rule\n",
    })
    found = FrozenOrderedDict({
        "config.yml": "a: 1\n",
        "deploy/compose.yaml": "b: 2\n",
    })
    write(root, files=FrozenOrderedDict({**allowed, **found}))
    tracked(root)
    given = context(root)
    assert isinstance(
        ran(repository_check("mode", given), given=given).status, Failed
    )
    *findings, summary = log(given, check="mode").splitlines()
    fix = (
        "is YAML; fix: rewrite it as TOML, or, if its tool reads only YAML,"
        " a `yaml-config` exception with its reason"
    )
    assert findings == [f"{path}: {fix}" for path in found]
    assert summary == "Found 2 issues"


def test_mode_passes_yaml_the_repository_excepts(root: Path) -> None:
    write(root, files=FrozenOrderedDict({"compose.yaml": "services: {}\n"}))
    write(
        root,
        files=FrozenOrderedDict({
            "exceptions.toml": entry("compose.yaml", rule="yaml-config")
        }),
    )
    tracked(root)
    given = context(root)
    assert ran(repository_check("mode", given), given=given) == Verdict(
        status=Passed()
    )
    (root / "compose.yaml").unlink()
    tracked(root)
    stale = context(root)
    assert isinstance(
        ran(repository_check("mode", stale), given=stale).status, Failed
    )
    assert "matches no finding" in log(stale, check="mode")


ACTION: Final = ".github/actions/build/action.yml"
SCRIPTED: Final = """\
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
    write(uvx, files=FrozenOrderedDict({ACTION: SCRIPTED}))
    given = linting(uvx)
    assert isinstance(ran(workflow(given), given=given).status, Failed)
    first, second, summary = log(given, check="workflows").splitlines()
    assert first.startswith(f"{ACTION}: step 1 uses `for`, `;` [workflows/run]")
    assert second.startswith(f"{ACTION}: step 2 uses `shell: python`")
    assert summary == "Found 2 issues"
    write(
        uvx,
        files=FrozenOrderedDict({
            "exceptions.toml": entry(ACTION, rule="workflows/run")
        }),
    )
    tracked(uvx)
    excepted = linting(uvx)
    assert ran(workflow(excepted), given=excepted) == Verdict(status=Passed())


PARTS: Final = """\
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
SOURCES: Final = FrozenOrderedDict({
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
    write(root, files=FrozenOrderedDict({**SOURCES, "checks.toml": PARTS}))
    tracked(root)
    given = context(root)
    check = repository_check("parts", given)
    assert (check.name, check.scope) == ("parts", "project")
    assert check.paths == ()
    assert isinstance(ran(check, given=given).status, Failed)
    web, run, summary = log(given, check="parts").splitlines()
    assert web.startswith("crates/web/index.ts: is typescript source that no")
    assert run.startswith("tools/run.py: is python source that no")
    assert "fix: declare a part of that language" in run
    assert summary == "Found 2 issues"


def test_parts_passes_source_the_repository_excepts_and_flags_stale_entries(
    root: Path,
) -> None:
    excepted = entry("tools/run.py", rule="parts") + entry(
        "crates/web/*", rule="parts"
    )
    write(
        root,
        files=FrozenOrderedDict({
            **SOURCES,
            "checks.toml": PARTS,
            "exceptions.toml": excepted,
        }),
    )
    tracked(root)
    given = context(root)
    assert ran(repository_check("parts", given), given=given) == Verdict(
        status=Passed()
    )
    assert log(given, check="parts") == PASSED
    write(
        root,
        files=FrozenOrderedDict({
            "exceptions.toml": excepted + entry("app/main.py", rule="parts")
        }),
    )
    (root.parent / "stale").mkdir()
    stale = context(root, logs=root.parent / "stale")
    assert isinstance(
        ran(repository_check("parts", stale), given=stale).status, Failed
    )
    finding, _ = log(stale, check="parts").splitlines()
    assert finding.startswith(
        "exceptions.toml (app/main.py, parts): matches no"
    )


def test_parts_passes_a_project_that_declares_no_parts(root: Path) -> None:
    write(root, files=SOURCES)
    tracked(root)
    given = context(root)
    assert ran(repository_check("parts", given), given=given) == Verdict(
        status=Passed()
    )
    assert log(given, check="parts") == "No parts declared\n"


def test_parts_fails_on_a_part_it_cannot_read(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "checks.toml": '[[part]]\nlanguage = "cobol"\npath = "."\n'
        }),
    )
    tracked(root)
    given = context(root)
    assert ran(repository_check("parts", given), given=given) == Verdict(
        status=Failed()
    )
    problem, _ = log(given, check="parts").splitlines()
    assert "has no known language" in problem
    write(root, files=FrozenOrderedDict({"checks.toml": PARTS}))
    _ = (root / "exceptions.toml").write_bytes(b"\xff")
    tracked(root)
    (root.parent / "broken").mkdir()
    broken = context(root, logs=root.parent / "broken")
    with pytest.raises(
        UnreadableError, match=r"^exceptions\.toml is not UTF-8"
    ):
        _ = ran(repository_check("parts", broken), given=broken)


def test_parts_keys_each_language_by_the_part_folder_that_holds_it(
    root: Path,
) -> None:
    write(root, files=FrozenOrderedDict({**SOURCES, "checks.toml": PARTS}))
    tracked(root)
    before = context(root)
    check = repository_check("parts", before)
    write(root, files=FrozenOrderedDict({"app/more.py": "", "notes.txt": ""}))
    tracked(root)
    assert read(context(root), check) == read(before, check)
    write(root, files=FrozenOrderedDict({"app/web.rs": ""}))
    tracked(root)
    after = context(root)
    assert read(after, check) != read(before, check)
    bare = replace(after, snapshot=NO_REPOSITORY)
    assert repository_check("parts", bare).run == Verdict(
        status=Skipped(reason=Reason(text=NO_REPOSITORY.error.message))
    )
    assert read(bare, check) is None
    assert ran(check, given=bare) == Verdict(
        status=Skipped(reason=Reason(text=NO_REPOSITORY.error.message))
    )


ROOT_CHECKS: Final = FrozenList((
    "doc-links",
    "glossary",
    "markdown",
    "mode",
    "parts",
))
BRANCHED_PARTS: Final = """\
[[part]]
language = "python"
path = "a"

[[part]]
language = "python"
path = "b"

[[part]]
language = "python"
path = "."
checks = ["doc-links", "glossary", "markdown", "mode", "parts"]
"""
BRANCH_BASE: Final = FrozenOrderedDict({
    "checks.toml": BRANCHED_PARTS,
    "GLOSSARY.md": GLOSSARY,
    "README.md": "[a](a/README.md) [b](b/README.md#b)\n",
    "tools/run": SCRIPT,
    "a/README.md": "# A\n",
    "a/app.py": "",
    "b/README.md": "# B\n",
    "b/lib.py": "",
})
BRANCH_A: Final = FrozenOrderedDict({
    "a/README.md": "# A\n\nA run.\n",
    "a/app.py": "A = 1\n",
    "a/new.py": "",
})
BRANCH_B: Final = FrozenOrderedDict({
    "b/README.md": "# B\n\nB run.\n",
    "b/lib.py": "B = 1\n",
})
SELECTIONS: Final = FrozenOrderedDict({
    "a": Selection(mode="verify"),
    "b": Selection(mode="verify"),
    ".": Selection(mode="verify", checks=ROOT_CHECKS),
})


def part_scopes(
    root: Path, part: str, selection: Selection, recorded: OrderedSet[str]
) -> FrozenList[Scoped]:
    given = context(root / part)
    checks = chosen_checks(
        selection,
        checks=repository_checks(
            given, policy=unpoliced, scan=unscanned, rules=("**/*.py",)
        ),
    )
    found = Passes(
        keys=keys(
            facts(),
            context=given,
            declared=checks,
            command_checks=NO_COMMAND_CHECKS,
        ).keys,
        recorded=FrozenOrderedSet(recorded),
    )
    project = Project(
        language="python",
        members=FrozenList(),
        command_checks=NO_COMMAND_CHECKS,
        context=given,
    )
    return FrozenList(
        scoped
        for planned in plan(
            selection, project=project, checks=checks, passes=found
        ).checks
        for scoped in planned.scopes
    )


def checked_out(root: Path, *edits: Mapping[str, str]) -> FrozenOrderedSet[str]:
    for files in (BRANCH_BASE, *edits):
        write(root, files=files)
    tracked(root)
    return FrozenOrderedSet(
        scoped.key or ""
        for part, selection in SELECTIONS.items()
        for scoped in part_scopes(root, part, selection, FrozenOrderedSet())
    )


def unproven(root: Path, recorded: OrderedSet[str]) -> FrozenList[str]:
    return FrozenList(
        part
        for part, selection in SELECTIONS.items()
        for scoped in part_scopes(root, part, selection, recorded)
        if scoped.action == "unproven"
    )


def test_merging_branches_that_touch_different_parts_keeps_every_pass(
    root: Path,
) -> None:
    second = checked_out(root, BRANCH_B)
    first = checked_out(root, BRANCH_A)
    _ = checked_out(root, BRANCH_A, BRANCH_B)
    assert unproven(root, first | second) == ()
    assert FrozenOrderedSet(unproven(root, first)) == FrozenOrderedSet(("b",))


def ruled(*names: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "pyproject.toml": "[project]\n",
        "src/app.py": "VALUE = 1\n",
        "tests/test_app.py": "def test_value() -> None:\n    pass\n",
        "config/rules/sgconfig.yml": RULES_CONFIG,
        **{
            f"config/rules/rules/{name}.yml": f"id: {name}\nlanguage: rust\n"
            for name in names
        },
        **{
            f"config/rules/tests/{name}-test.yml": f"id: {name}\nvalid: []\n"
            for name in names
        },
    })


def tree_keys(
    root: Path, trees: Mapping[str, Mapping[str, str]]
) -> FrozenOrderedDict[str, FrozenOrderedDict[str, str]]:
    write(
        root,
        files=FrozenOrderedDict({
            "checks.toml": "".join(
                f'[[part]]\nlanguage = "python"\npath = "{tree}"\n'
                for tree in trees
            ),
            **{
                f"{tree}/{path}": text
                for tree, files in trees.items()
                for path, text in files.items()
            },
        }),
    )
    tracked(root)
    command_checks = load_command_checks(
        APPLIED, language="python", packages=None
    )
    return FrozenOrderedDict(
        (tree, tree_key(context(root / tree), command_checks)) for tree in trees
    )


def tree_key(
    given: Context, command_checks: CommandChecks
) -> FrozenOrderedDict[str, str]:
    declared = (
        *repository_checks(
            given, policy=unpoliced, scan=unscanned, rules=("**/*.py",)
        ),
        Check(name="test", scope="project", run=unpoliced),
        Check(
            name="mutation",
            scope="modules",
            run=unpoliced,
            packages=FrozenList(("src/app.py",)),
        ),
    )
    owned = replace(facts(), claimed=claimed(given))
    keyed = labelled(
        keys(
            owned,
            context=given,
            declared=declared,
            command_checks=command_checks,
        )
    )
    alone = labelled(
        keys(
            owned,
            context=given,
            declared=declared[-1:],
            command_checks=NO_COMMAND_CHECKS,
        )
    )
    assert alone.items() <= keyed.items()
    return keyed


def test_two_branches_adding_rules_keep_every_pass_but_the_applied_command_check(
    root: Path,
) -> None:
    found = tree_keys(
        root,
        FrozenOrderedDict({
            "main": ruled("bool"),
            "alpha": ruled("bool", "alpha"),
            "beta": ruled("bool", "beta"),
            "merged": ruled("bool", "alpha", "beta"),
        }),
    )
    merged = found.get("merged")
    assert merged is not None
    assert FrozenList(
        key for key in merged if key.startswith("rule-cases")
    ) == (
        "rule-cases config/rules/rules/alpha.yml",
        "rule-cases config/rules/rules/beta.yml",
        "rule-cases config/rules/rules/bool.yml",
    )
    for branch, tree in found.items():
        if branch != "merged":
            assert changed_keys(tree, after=merged) == ("command applied",)


def test_a_rule_s_cases_key_on_its_rule_its_case_and_its_config(
    root: Path,
) -> None:
    rule = "config/rules/rules/alpha.yml"
    case = "config/rules/tests/alpha-test.yml"
    alpha = f"rule-cases {rule}"
    found = tree_keys(
        root,
        FrozenOrderedDict({
            "before": ruled("alpha", "beta"),
            "rule": FrozenOrderedDict({
                **ruled("alpha", "beta"),
                rule: "id: alpha\n",
            }),
            "case": FrozenOrderedDict({
                **ruled("alpha", "beta"),
                case: "id: alpha\n",
            }),
            "config": FrozenOrderedDict({
                **ruled("alpha", "beta"),
                "config/rules/sgconfig.yml": "ruleDirs: []\n",
            }),
        }),
    )
    before = found.get("before")
    assert before is not None
    configured = found.get("config")
    assert configured is not None
    for edited, tree in found.items():
        if edited in {"rule", "case"}:
            assert changed_keys(before, after=tree) == (
                alpha,
                "command applied",
            )
    assert changed_keys(before, after=configured) == (
        alpha,
        "rule-cases config/rules/rules/beta.yml",
        "command applied",
    )


def test_mode_keys_on_what_it_flags_and_not_on_each_file(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "run.py": SCRIPT,
            "go.sh": "echo\n",
            "notes.yml": "a: 1\n",
        }),
    )
    tracked(root)
    given = context(root)
    check = repository_check("mode", given)
    excepted = read_by_globs(
        FrozenList(
            File(path=found.path, blob=f"{found.mode} {found.blob}")
            for found in ok(given.snapshot).worktree
        ),
        globs=(EXCEPTIONS,),
    )
    flagged = digest((
        excepted,
        "staged run.py",
        "unstaged run.py",
        "shell go.sh",
        "yaml notes.yml",
    ))
    assert read(given, check) == flagged
    write(root, files=FrozenOrderedDict({"plain.txt": "text\n"}))
    tracked(root)
    assert read(context(root), check) == flagged


def test_mode_keys_on_the_root_exceptions_only(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "run.py": SCRIPT,
            "exceptions.toml": "",
            "app/exceptions.toml": "",
        }),
    )
    tracked(root)
    part = root / "app"
    check = repository_check("mode", context(part))
    before = read(context(part), check)
    write(root, files=FrozenOrderedDict({"app/exceptions.toml": "# part\n"}))
    tracked(root)
    assert read(context(part), check) == before
    write(root, files=FrozenOrderedDict({"exceptions.toml": "# root\n"}))
    tracked(root)
    assert read(context(part), check) != before


def rule_tested(invocation: Invocation) -> Finished:
    _, *arguments = invocation.argv
    told = f"{' '.join(arguments)}\n".encode()
    return Finished(status=int("b/sgconfig.yml" in arguments), stdout=told)


def test_rule_cases_test_the_selected_rules_of_each_config(root: Path) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "a/sgconfig.yml": RULES_CONFIG,
            "a/rules/x.y.yml": "",
            "a/rules/w.yml": "",
            "b/sgconfig.yml": RULES_CONFIG,
            "b/rules/z.yml": "",
        }),
    )
    tracked(root)
    given = context(root, tools=faked(rule_tested))
    check = repository_check("rule-cases", given)
    assert (check.scope, check.tools) == ("files", ("AST_GREP",))
    assert check.packages == (
        "a/rules/w.yml",
        "a/rules/x.y.yml",
        "b/rules/z.yml",
    )
    chosen = ("a/rules/x.y.yml", "a/rules/w.yml", "b/rules/z.yml", "gone.yml")
    assert ran(check, given=given, selected=chosen) == Verdict(
        status=Failed(), passed=FrozenList(chosen[:2])
    )
    pinned = f"-q --from ast-grep-cli=={PINS.AST_GREP} ast-grep test"
    tested = f"{pinned} --config {{}}/sgconfig.yml --skip-snapshot-tests"
    assert log(given, check="rule-cases").splitlines() == [
        f"{tested.format('a')} --filter ^(?:x\\.y|w)$",
        f"{tested.format('b')} --filter ^(?:z)$",
    ]
    assert ran(check, given=given, selected=chosen[:2]) == Verdict(
        status=Passed()
    )
    missing = context(root, tools=faked(printed(status=NOT_STARTED)))
    assert ran(check, given=missing, selected=chosen) == Verdict(
        status=Skipped(
            reason=Reason(text="uvx not installed", fix="install uvx")
        )
    )


def test_a_nested_part_s_rule_folder_leaves_the_outer_part_s_keys(
    root: Path,
) -> None:
    write(
        root,
        files=FrozenOrderedDict({
            "checks.toml": (
                '[[part]]\nlanguage = "python"\npath = "outer"\n\n'
                '[[part]]\nlanguage = "typescript"\npath = "outer/inner"\n'
            ),
            "outer/inner/sgconfig.yml": RULES_CONFIG,
            "outer/inner/rules/a.yml": "id: a\n",
            "outer/inner/tests/a-test.yml": "id: a\n",
        }),
    )
    tracked(root)
    assert claimed(context(root / "outer")) == FrozenOrderedSet((
        "inner/rules/a.yml",
        "inner/tests/a-test.yml",
        "inner/sgconfig.yml",
    ))
