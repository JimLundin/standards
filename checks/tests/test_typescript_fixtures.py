"""typescript/check.sh on the fixture workspaces of typescript/fixtures.

The `typescript-fixtures` suite of checks.toml runs this file by name at
tier step, since its npm install needs Node and the network; a name without
the `test_` prefix keeps it out of the test unit.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
lazy from collections.abc import Iterable, Mapping, Sequence

import pytest
from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.decoding import JsonValue, decode_json
from checks.base.values import required
from checks.gates.shared import CHANGED
from checks.rules.typescript.knip import KnipFields
from tests.helpers import STANDARDS, entry
from tests.test_lib import git

TYPESCRIPT = STANDARDS / "typescript"
FIXTURES = TYPESCRIPT / "fixtures"
COMPLIANT = "compliant"
# The standard's config files that a project copies to its root. Oxlint,
# knip and vitest run on the standard's configs, as in a project without its own.
COPIED = FrozenList(("stryker.config.json", "tsconfig.base.json"))
OUTCOMES = FrozenOrderedSet(("ok", "flaky", "skip", "FAIL"))
NO_FILES: FrozenOrderedDict[str, str] = FrozenOrderedDict()
LOGS = re.compile(r"^tier: \w+, logs: (.+)$")
# Oxlint's unix format, and the stale exceptions typescript-lint-stale prints.
UNIX = re.compile(
    r"(?P<path>[^:\s][^:]*):(?P<line>\d+):\d+: .* \[(?:Error|Warning)(?:/(?P<rule>[^\]]+))?\]"
)
STALE = re.compile(r"exceptions\.toml \(.+?\): .*")
# The headings of knip's symbols table, which count its issues, and the
# symbol a Python finding names.
KNIP_TITLES = (
    "Unused|Unlisted|Unresolved|Duplicate|Referenced|Circular|Exports?"
)
KNIP_HEADING = re.compile(
    rf"^(?:{KNIP_TITLES}) [^(\n]+\((\d+)\)$", re.MULTILINE
)
SYMBOL = re.compile(r"`([^`]+)`")
# The problems the measure units' rules print, each on a path and maybe a line.
LOCATED = re.compile(r"(?P<path>[^\s:].*?)(?::(?P<line>\d+))?: (?P<message>.+)")
MEASURES = FrozenList(("api", "shell", "shell-share", "entry"))
TEST_UNITS = FrozenList(("test", "test-release", "mutation"))
# A mutant Stryker's clear-text reporter lists as one no test killed.
SURVIVOR = re.compile(r"^\[(?:Survived|NoCoverage)\] ", re.MULTILINE)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: str
    summary: str
    findings: str


@dataclass(frozen=True, slots=True)
class Checked:
    status: int
    units: FrozenOrderedDict[str, Verdict]

    def failing(self) -> FrozenOrderedDict[str, Verdict]:
        return FrozenOrderedDict(
            (name, verdict)
            for name, verdict in self.units.items()
            if verdict.outcome not in {"ok", "flaky"}
        )


@dataclass(frozen=True, slots=True)
class Fixtures:
    """Checks a fixture tree in a throwaway git project whose origin is a
    bare repository beside it.

    A project is the compliant tree with the standard's copied config at its
    root, then the named tree, which holds only the files it changes, then
    `files`, each a path and its text. Its node_modules link to one install
    of the compliant tree, so a tree can't add a dependency.
    """

    root: Path
    template: Path

    def check(
        self,
        tier: str,
        tree: str = COMPLIANT,
        files: Mapping[str, str] = NO_FILES,
        *,
        unit: str = "",
    ) -> Checked:
        flags = (f"--checks={unit}",) if unit else ()
        return self.run(tier, self.project(tree, files), *flags)

    def run(self, tier: str, project: Path, *flags: str) -> Checked:
        """Runs the bash gate and, unless it only verified recorded passes,
        holds the Python gate to it on the same tree. A verifying run has no
        problems to compare, and a Python run there would record a pass the
        next verification of the tree could reuse."""
        done = self.done(tier, project, *flags)
        found = checked(done.returncode, done.stdout)
        if "--verify" not in flags:
            self.compare_static(project, found)
            self.compare_tested(project, found)
        return found

    def compare_static(self, project: Path, found: Checked) -> None:
        """Holds the Python gate's lint, unused and measure units to the
        problems the bash gate found on the same tree."""
        if "lint" in found.units:
            assert_same_lint(
                required(found.units, "lint"),
                self.gated(project, "commit", "lint"),
            )
        for unit, at in (("unused", "commit"), ("unused-tests", "step")):
            if unit in found.units:
                assert_same_unused(
                    required(found.units, unit), self.gated(project, at, unit)
                )
        measured = FrozenList(unit for unit in MEASURES if unit in found.units)
        if measured:
            gated = self.all_gated(project, "commit", measured)
            for unit in measured:
                assert_same_measure(
                    required(found.units, unit), required(gated, unit)
                )

    def compare_tested(self, project: Path, found: Checked) -> None:
        """Holds the Python gate's test and mutation units to the bash
        gate's on the same tree, in one run of the tier the bash gate ran."""
        tested = FrozenList(unit for unit in TEST_UNITS if unit in found.units)
        if not tested:
            return
        at = "step" if tested == ("test",) else "release"
        gated = self.all_gated(project, at, tested)
        for unit in tested:
            assert_same_tested(
                required(found.units, unit), required(gated, unit)
            )

    def gated(self, project: Path, tier: str, check: str) -> Gated:
        """Runs one unit of the project through the Python gate: lint and
        unused at commit, whose run is that of every tier, and unused-tests
        at step, where the bash gate ran it."""
        return required(self.all_gated(project, tier, (check,)), check)

    def all_gated(
        self, project: Path, tier: str, checks: Sequence[str]
    ) -> FrozenOrderedDict[str, Gated]:
        """Runs the named units of the project through the Python gate in
        one run, as the measure units share one measurement."""
        done = subprocess.run(
            (
                sys.executable,
                "-m",
                "checks",
                "gate",
                "typescript",
                tier,
                f"--checks={','.join(checks)}",
                "--no-cache",
                str(project),
            ),
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "STANDARDS_CACHE": str(self.root / "cache")},
        )
        units = FrozenList(
            decode_json(line, UnitRecord)
            for line in done.stdout.splitlines()
            if line.endswith('"record":"unit"}')
        )
        assert sorted(unit.unit for unit in units) == sorted(checks), units
        return FrozenOrderedDict(
            (
                unit.unit,
                Gated(
                    unit.status,
                    FrozenList(unit.findings),
                    Path(unit.log).read_text(
                        encoding="utf-8", errors="replace"
                    ),
                ),
            )
            for unit in units
        )

    def done(
        self, tier: str, project: Path, *flags: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ("bash", str(TYPESCRIPT / "check.sh"), tier, str(project), *flags),
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "STANDARDS_CACHE": str(self.root / "cache")},
        )

    def project(self, tree: str, files: Mapping[str, str]) -> Path:
        work = Path(tempfile.mkdtemp(prefix=f"{tree}.", dir=self.root))
        project = work / "project"
        lay(self.template, work)
        if tree != COMPLIANT:
            lay(FIXTURES / tree, project)
        for path, text in files.items():
            target = project / path
            target.parent.mkdir(parents=True, exist_ok=True)
            baseline = (
                target.read_text() + "\n"
                if path == "exceptions.toml" and target.is_file()
                else ""
            )
            _ = target.write_text(baseline + text, newline="\n")
        if tree != COMPLIANT or files:
            _ = git(project, "add", "-A")
            if git(project, "diff", "--cached", "--name-only"):
                _ = git(project, "commit", "-q", "-m", "overlay")
        _ = shutil.copytree(
            self.template / "project" / "node_modules",
            project / "node_modules",
            symlinks=True,
            copy_function=os.link,
        )
        return project


@dataclass(frozen=True, slots=True)
class UnitFinding:
    rule: str
    message: str
    path: str | None
    line: int | None


@dataclass(frozen=True, slots=True)
class UnitRecord:
    unit: str
    status: str
    log: str
    findings: Sequence[UnitFinding] = ()


@dataclass(frozen=True, slots=True)
class Problem:
    path: str
    line: int
    rule: str


@dataclass(frozen=True, slots=True)
class Gated:
    status: str
    findings: FrozenList[UnitFinding]
    log: str


def problems(found: Iterable[Problem]) -> FrozenList[Problem]:
    return FrozenList(
        sorted(
            found,
            key=lambda problem: (problem.path, problem.line, problem.rule),
        )
    )


def bash_problem(line: str) -> Problem | None:
    if found := UNIX.fullmatch(line):
        path, number, rule = found.group("path", "line", "rule")
        return Problem(path, int(number), rule or "oxlint")
    if STALE.fullmatch(line):
        return Problem("exceptions.toml", 0, "stale-exception")
    return None


def bash_problems(findings: str) -> FrozenList[Problem]:
    return problems(
        found
        for line in findings.splitlines()
        if (found := bash_problem(line)) is not None
    )


def assert_same_lint(bash: Verdict, python: Gated) -> None:
    """Both gates' lint finds the same problems on a tree: the bash gate's
    from its log, the Python gate's from its findings."""
    if bash.summary.startswith("passed (recorded)"):
        assert python.status == "passed", python
        return
    assert (bash.outcome, python.status) in {
        ("ok", "passed"),
        ("FAIL", "failed"),
    }, (bash, python)
    assert bash_problems(bash.findings) == problems(
        Problem(finding.path or "", finding.line or 0, finding.rule)
        for finding in python.findings
    ), (bash.findings, python.log)


def assert_same_unused(bash: Verdict, python: Gated) -> None:
    """Both gates' knip units find the same problems on a tree: as many
    issues as the headings of the bash gate's knip table count, each on a row
    of that table naming its symbol and file, and the same stale exceptions.
    """
    if bash.summary.startswith("passed (recorded)"):
        assert python.status == "passed", python
        return
    assert (bash.outcome, python.status) in {
        ("ok", "passed"),
        ("FAIL", "failed"),
    }, (bash, python)
    issues = FrozenList(
        finding
        for finding in python.findings
        if finding.rule != "stale-exception"
    )
    assert sum(map(int, KNIP_HEADING.findall(bash.findings))) == len(issues), (
        bash.findings,
        python.findings,
    )
    for finding in issues:
        symbol = SYMBOL.search(finding.message)
        assert symbol, finding
        first, *_ = symbol.group(1).split(", ")
        row = rf"^(?:{re.escape(first)} +)?{re.escape(finding.path or '')}\b"
        assert re.search(row, bash.findings, re.MULTILINE), (
            finding,
            bash.findings,
        )
    stale = FrozenList(
        finding.message
        for finding in python.findings
        if finding.rule == "stale-exception"
    )
    assert len(stale) == len(STALE.findall(bash.findings)), (
        bash.findings,
        stale,
    )


def lay(source: Path, target: Path) -> None:
    if source.is_dir():
        _ = shutil.copytree(
            source,
            target,
            ignore=shutil.ignore_patterns("node_modules"),
            dirs_exist_ok=True,
        )
    else:
        _ = shutil.copyfile(source, target)


def measure_line(finding: UnitFinding) -> str:
    place = f"{finding.path}:{finding.line}" if finding.line else finding.path
    return f"{place}: {finding.message}"


def assert_same_measure(bash: Verdict, python: Gated) -> None:
    """Both gates' measure units find the same problems on a tree: each a
    line of the rule's output in the bash gate's log, a finding of the Python
    gate, and the same number of stale exceptions."""
    if bash.summary.startswith("passed (recorded)"):
        assert python.status == "passed", python
        return
    assert (bash.outcome, python.status) in {
        ("ok", "passed"),
        ("FAIL", "failed"),
    }, (bash, python)
    lines = bash.findings.splitlines()
    issues = FrozenList(
        finding
        for finding in python.findings
        if finding.rule != "stale-exception"
    )
    assert sorted(map(measure_line, issues)) == sorted(
        line
        for line in lines
        if LOCATED.fullmatch(line) and not STALE.fullmatch(line)
    ), (bash.findings, python.findings)
    assert len(python.findings) - len(issues) == len(
        FrozenList(line for line in lines if STALE.fullmatch(line))
    ), (bash.findings, python.findings)


def assert_same_tested(bash: Verdict, python: Gated) -> None:
    """Both gates' test and mutation units end alike on a tree, and the
    Python gate's mutation finds the mutants no test killed that Stryker's
    clear-text report lists and the same number of stale exceptions."""
    if bash.summary.startswith("passed (recorded)"):
        assert python.status == "passed", python
        return
    assert (bash.outcome, python.status) in {
        ("ok", "passed"),
        ("FAIL", "failed"),
        ("skip", "skipped"),
    }, (bash, python)
    stale = FrozenList(
        finding
        for finding in python.findings
        if finding.rule == "stale-exception"
    )
    assert len(stale) == len(STALE.findall(bash.findings)), (
        bash.findings,
        python.findings,
    )
    survivors = FrozenList(
        finding
        for finding in python.findings
        if finding.rule.startswith("stryker/")
    )
    assert len(survivors) == len(SURVIVOR.findall(bash.findings)), (
        bash.findings,
        python.findings,
    )


def checked(status: int, stdout: str) -> Checked:
    lines = stdout.splitlines()
    logs = next(
        (Path(found.group(1)) for line in lines if (found := LOGS.match(line))),
        None,
    )
    units: list[tuple[str, Verdict]] = []
    for line in lines:
        name, outcome, summary = (*line.split(maxsplit=2), "", "")[:3]
        if outcome not in OUTCOMES:
            continue
        log = logs / f"{name}.log" if logs else None
        findings = log.read_text() if log and log.exists() else ""
        units.append((name, Verdict(outcome, summary, ANSI.sub("", findings))))
    return Checked(status, FrozenOrderedDict(units))


@pytest.fixture(scope="session")
def fixtures(tmp_path_factory: pytest.TempPathFactory) -> Fixtures:
    root = tmp_path_factory.mktemp("typescript")
    template = root / "template"
    project = template / "project"
    lay(FIXTURES / COMPLIANT, project)
    for name in COPIED:
        lay(TYPESCRIPT / name, project / name)
    _ = git(template, "init", "-q", "--bare", "origin.git")
    _ = git(project, "init", "-q")
    _ = git(project, "config", "user.name", "fixture")
    _ = git(project, "config", "user.email", "fixture@example.com")
    _ = git(project, "remote", "add", "origin", "../origin.git")
    _ = git(project, "add", "-A")
    _ = git(project, "commit", "-q", "-m", "baseline")
    _ = subprocess.run(
        ("npm", "ci", "--no-audit", "--no-fund", "--loglevel=error"),
        cwd=project,
        check=True,
    )
    return Fixtures(root, template)


def test_fixture_projects_share_a_baseline_and_isolate_changes(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/extra.ts"
    baseline = fixtures.project(COMPLIANT, NO_FILES)
    overlaid = fixtures.project(COMPLIANT, {path: "export const extra = 1;\n"})
    assert git(overlaid, "rev-parse", "HEAD^") == git(
        baseline, "rev-parse", "HEAD"
    )
    assert (
        git(
            overlaid, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"
        ).strip()
        == path
    )
    assert not (baseline / path).exists()
    assert git(baseline, "remote", "get-url", "origin") == git(
        overlaid, "remote", "get-url", "origin"
    )
    _ = git(overlaid, "push", "origin", "HEAD:refs/heads/overlay")
    assert not git(baseline, "ls-remote", "origin", "refs/heads/overlay")


COMMIT_UNITS = FrozenList((
    "exceptions",
    "workflows",
    "doc-links",
    "glossary",
    "mode",
    "format",
    "lint",
    "types",
    "unused",
    "api",
    "shell",
    "shell-share",
    "entry",
))

STEP_UNITS = FrozenList((
    *COMMIT_UNITS[:9],
    "unused-tests",
    *COMMIT_UNITS[9:],
    "test",
))


def assert_workflows_only_skipped(run: Checked) -> None:
    assert run.status == 0, run.failing()
    assert run.failing() == {
        "workflows": Verdict("skip", "no workflows in .github/workflows", "")
    }


@pytest.mark.parametrize(
    ("tier", "units"),
    [("commit", COMMIT_UNITS), ("step", STEP_UNITS)],
    ids=["commit", "step"],
)
def test_the_compliant_tree_passes_with_workflows_skipped(
    fixtures: Fixtures, tier: str, units: FrozenList[str]
) -> None:
    run = fixtures.check(tier)
    assert_workflows_only_skipped(run)
    assert FrozenList(run.units) == units


def test_concurrent_tool_installs_are_reused_without_npm_or_npx(
    fixtures: Fixtures, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = Fixtures(tmp_path, fixtures.template)
    first = shared.project(COMPLIANT, NO_FILES)
    second = shared.project(COMPLIANT, NO_FILES)
    selection = "--checks=format,types,unused,unused-tests"
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = (
            pool.submit(shared.run, "step", first, selection, "--no-cache"),
            pool.submit(shared.run, "step", second, selection, "--no-cache"),
        )
        for run in runs:
            cold = run.result()
            assert cold.status == 0, cold.failing()

    lock = TYPESCRIPT / "tools" / "package-lock.json"
    digest = sha256(lock.read_bytes()).hexdigest()[:16]
    (install,) = (tmp_path / "cache" / "typescript-tools").iterdir()
    assert install.name == digest
    assert FrozenOrderedSet(
        path.name for path in install.iterdir()
    ) == FrozenOrderedSet(("node_modules", "package-lock.json", "package.json"))

    for command in ("npm", "npx"):
        blocked = tmp_path / command
        _ = blocked.write_text("#!/usr/bin/env bash\nexit 99\n", newline="\n")
        blocked.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)

    warm = shared.run("step", first, selection, "--no-cache")
    assert warm.status == 0, warm.failing()
    assert FrozenList(warm.units) == (
        "format",
        "types",
        "unused",
        "unused-tests",
    )


INDEX = (FIXTURES / COMPLIANT / "packages/core/src/index.ts").read_text()
CASING = """export const upper = (text: string): string => text.toUpperCase();

export const lower = (text: string): string => text.toLowerCase();
"""
CASED = """import { describe, expect, it } from "@effect/vitest";
import { lower } from "./casing.ts";

describe(lower, () => {
  it("lowers a name", () => {
    expect.hasAssertions();
    expect(lower("Ada")).toBe("ada");
  });
});
"""


def casing(imported: str, name: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "packages/core/src/casing.ts": CASING,
        "packages/core/src/casing.test.ts": CASED,
        "packages/core/src/index.ts": (
            f'import {{ {imported} }} from "./casing.ts";\n'
            + INDEX.replace("${greeting.name}", f"${{{name}}}")
        ),
    })


def test_an_export_only_a_test_imports_fails_unused_naming_it(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit", unit="unused", files=casing("upper", "upper(greeting.name)")
    )
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    assert re.search(
        r"^lower +packages/core/src/casing\.ts", unused.findings, re.MULTILINE
    )


def test_an_export_an_entry_also_imports_passes_unused(
    fixtures: Fixtures,
) -> None:
    files = casing("lower, upper", "lower(upper(greeting.name))")
    run = fixtures.check("commit", unit="unused", files=files)
    unused = required(run.units, "unused")
    assert unused.outcome == "ok", unused.findings


HELPER = FrozenOrderedDict({
    "packages/core/test/named.ts": 'export const named = "Ada";\n'
})


def test_a_test_helper_no_test_imports_fails_unused_tests_naming_it(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("step", unit="unused-tests", files=HELPER)
    unused_tests = required(run.units, "unused-tests")
    assert unused_tests.outcome == "FAIL"
    assert "packages/core/test/named.ts" in unused_tests.findings


def test_unused_tests_honours_an_unused_exception(fixtures: Fixtures) -> None:
    files = {
        **HELPER,
        "exceptions.toml": (
            "[[exception]]\n"
            'path = "packages/core/test/**"\n'
            'rule = "unused"\n'
            'reason = "a fixture"\n'
        ),
    }
    run = fixtures.check("step", files=files)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "ok", exceptions.findings
    unused_tests = required(run.units, "unused-tests")
    assert unused_tests.outcome == "ok", unused_tests.findings


def test_a_named_unused_exception_on_a_typescript_path_fails_exceptions(
    fixtures: Fixtures,
) -> None:
    files = {
        "exceptions.toml": (
            "[[exception]]\n"
            'path = "packages/core/src/index.ts"\n'
            'rule = "unused"\n'
            'reason = "a fixture"\n'
            'names = ["greet"]\n'
        )
    }
    run = fixtures.check("commit", unit="exceptions", files=files)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "packages/core/src/index.ts" in exceptions.findings
    assert "names items" in exceptions.findings


DEPENDENCIES = FrozenList(("dependencies", "devDependencies"))


def piped(manifest: str) -> FrozenOrderedDict[str, str]:
    fields = decode_json(
        (FIXTURES / COMPLIANT / manifest).read_text(), dict[str, JsonValue]
    )
    keys = FrozenList(fields)
    at = min(keys.index(key) for key in DEPENDENCIES if key in fields)
    piping = {
        **dict(tuple(fields.items())[:at]),
        "scripts": {"pipe": "wasm-pack build ../crates/web"},
        **dict(tuple(fields.items())[at:]),
    }
    return FrozenOrderedDict({manifest: f"{json.dumps(piping, indent=2)}\n"})


def named_exception(path: str, names: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "exceptions.toml": (
            "[[exception]]\n"
            f'path = "{path}"\n'
            'rule = "unused"\n'
            'reason = "a Rust tool installed outside npm"\n'
            f"names = {names}\n"
        )
    })


def test_a_script_running_an_unlisted_binary_fails_unused_tests_naming_it(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "step", unit="unused-tests", files=piped("package.json")
    )
    unused_tests = required(run.units, "unused-tests")
    assert unused_tests.outcome == "FAIL"
    assert re.search(
        r"^wasm-pack +package\.json", unused_tests.findings, re.MULTILINE
    )


def test_an_unused_exception_naming_a_binary_on_package_json_covers_it(
    fixtures: Fixtures,
) -> None:
    files = {
        **piped("package.json"),
        **named_exception("package.json", '["wasm-pack"]'),
    }
    run = fixtures.check("step", files=files)
    assert_workflows_only_skipped(run)


def test_a_name_on_package_json_that_matches_no_knip_finding_fails_as_stale(
    fixtures: Fixtures,
) -> None:
    manifest = "packages/core/package.json"
    files = {
        **piped(manifest),
        **named_exception(manifest, '["wasm-pack", "cargo"]'),
    }
    run = fixtures.check("step", unit="unused-tests", files=files)
    unused_tests = required(run.units, "unused-tests")
    assert unused_tests.outcome == "FAIL"
    assert (
        f"exceptions.toml ({manifest}): unused name `cargo` matches no"
        " finding; fix: remove it from `names`"
    ) in unused_tests.findings
    assert "`wasm-pack`" not in unused_tests.findings
    assert "Unlisted binaries" not in unused_tests.findings


@pytest.mark.parametrize("unused_package", [False, True])
def test_knip_checks_the_dependencies_of_the_fallback_stryker_config(
    fixtures: Fixtures, *, unused_package: bool
) -> None:
    project = fixtures.project(COMPLIANT, NO_FILES)
    _ = git(project, "rm", "-q", "stryker.config.json")
    if unused_package:
        path = project / "package.json"
        manifest = decode_json(path.read_text(), dict[str, JsonValue])
        dependencies = required(manifest, "devDependencies")
        assert isinstance(dependencies, dict)
        _ = path.write_text(
            json.dumps({
                **manifest,
                "devDependencies": {**dependencies, "picocolors": "1.1.1"},
            })
        )
    run = fixtures.run("step", project, "--checks=unused-tests")
    unused = required(run.units, "unused-tests")
    assert unused.outcome == ("FAIL" if unused_package else "ok"), (
        unused.findings
    )
    assert "@stryker-mutator/" not in unused.findings
    assert ("picocolors" in unused.findings) is unused_package


def test_unused_tests_does_not_run_at_commit(fixtures: Fixtures) -> None:
    run = fixtures.check("commit", files=HELPER)
    assert "unused" in run.units
    assert "unused-tests" not in run.units


NAMED = """import { describe, expect, it } from "@effect/vitest";
import { named } from "../test/named.ts";

describe("named", () => {
  it("names Ada", () => {
    expect.hasAssertions();
    expect(named).toBe("Ada");
  });
});
"""


def test_a_test_helper_a_test_imports_passes_unused(fixtures: Fixtures) -> None:
    files = {**HELPER, "packages/core/src/named.test.ts": NAMED}
    run = fixtures.check("commit", unit="unused", files=files)
    unused = required(run.units, "unused")
    assert unused.outcome == "ok", unused.findings


CLI = FrozenOrderedDict({
    "src/cli.ts": (
        'import { Effect } from "effect";\n'
        'import { shout } from "./extra.ts";\n'
        "\n"
        'Effect.runSync(Effect.sync(() => shout("Ada")));\n'
    ),
    "src/extra.ts": (
        "export const shout = (text: string): string => text.toUpperCase();\n"
    ),
})


def test_a_drift_exception_no_longer_allows_a_knip_ignore(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/casing.ts"
    files = {
        **casing("upper", "upper(greeting.name)"),
        "knip.json": f'{{ "ignore": ["{path}"] }}\n',
        "exceptions.toml": (
            "[[exception]]\n"
            'path = "knip.json"\n'
            f'rule = "drift:ignore:{path}"\n'
            'reason = "a fixture"\n'
        ),
    }
    run = fixtures.check("commit", unit="exceptions", files=files)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert f"knip.json: ignore sets `{path}`" in exceptions.findings


def test_a_tracked_file_git_ignores_fails_exceptions_naming_it(
    fixtures: Fixtures,
) -> None:
    dead = "packages/core/src/dead.ts"
    project = fixtures.project(
        COMPLIANT,
        {
            ".gitignore": f"node_modules/\n{dead}\n",
            dead: "export const dead = 1;\n",
        },
    )
    _ = git(project, "add", "-f", dead)
    _ = git(project, "commit", "-q", "-m", "ignored")
    run = fixtures.run("commit", project, "--checks=exceptions")
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert f"{dead}: git ignores" in exceptions.findings


def test_an_entry_naming_an_ignored_untracked_file_fails_exceptions(
    fixtures: Fixtures,
) -> None:
    hidden = (
        'import { shout } from "./extra.ts";\n\nconsole.log(shout("Ada"));\n'
    )
    run = fixtures.check(
        "commit",
        unit="exceptions",
        files={
            ".gitignore": "node_modules/\nsrc/hidden.ts\n",
            "src/hidden.ts": hidden,
            "src/extra.ts": required(CLI, "src/extra.ts"),
            "knip.json": '{ "entry": ["src/hidden.ts!"] }\n',
        },
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "entry names the unlisted file `src/hidden.ts!`" in (
        exceptions.findings
    )


KNIP = (FIXTURES / COMPLIANT / "knip.json").read_text()


def test_a_default_entry_nothing_declares_fails_unused(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", unit="unused", files=CLI)
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    assert re.search(r"^src/extra\.ts", unused.findings, re.MULTILINE)


def test_a_declared_entry_keeps_its_file_and_imports(
    fixtures: Fixtures,
) -> None:
    config = decode_json(KNIP, KnipFields)
    declared: KnipFields = {**config, "entry": ["src/cli.ts!"]}
    run = fixtures.check(
        "commit", files={**CLI, "knip.json": json.dumps(declared)}
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "ok", exceptions.findings
    unused = required(run.units, "unused")
    assert unused.outcome == "ok", unused.findings


def exporting_every_source() -> str:
    path = FIXTURES / COMPLIANT / "packages/core/package.json"
    export = '"exports": "./src/index.ts"'
    text = path.read_text()
    assert export in text
    return text.replace(
        export, '"exports": {".": "./src/index.ts", "./*": "./src/*.ts"}'
    )


def test_an_exports_pattern_leaves_an_unimported_file_s_exports_in_unused(
    fixtures: Fixtures,
) -> None:
    files = {
        "packages/core/package.json": exporting_every_source(),
        "packages/core/src/casing.ts": CASING,
        "packages/core/src/casing.test.ts": CASED,
    }
    run = fixtures.check("commit", unit="unused", files=files)
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    for name in ("upper", "lower"):
        assert re.search(
            rf"^{name} +packages/core/src/casing\.ts",
            unused.findings,
            re.MULTILINE,
        )


def test_a_knip_tag_fails_exceptions_under_a_comment_exception(
    fixtures: Fixtures,
) -> None:
    files = {
        **casing("upper", "upper(greeting.name)"),
        "packages/core/src/casing.ts": CASING.replace(
            "export const lower", "/** @public */\nexport const lower"
        ),
        "exceptions.toml": (
            "[[exception]]\n"
            'path = "packages/core/src/casing.ts"\n'
            'rule = "comment"\n'
            'reason = "a fixture"\n'
        ),
    }
    run = fixtures.check("commit", unit="exceptions", files=files)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert (
        "packages/core/src/casing.ts:3: knip tag `@public`"
        in exceptions.findings
    )


def depending_on_vue() -> str:
    path = FIXTURES / COMPLIANT / "packages/ui/package.json"
    used = '"react": "19.3.1"'
    text = path.read_text()
    assert used in text
    return text.replace(used, f'{used},\n    "vue": "3.5.13"')


def test_an_unimported_vue_file_fails_unused(fixtures: Fixtures) -> None:
    files = {
        "packages/ui/package.json": depending_on_vue(),
        "packages/ui/src/Dead.vue": "<template><p>dead</p></template>\n",
    }
    run = fixtures.check("commit", unit="unused", files=files)
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    assert "packages/ui/src/Dead.vue" in unused.findings


GENERATED = FrozenOrderedDict({
    "packages/core/src/core.ts": (
        "export const kept = 1;\n\nexport const spare = 2;\n"
    ),
    "packages/core/src/generated/api.ts": (
        "export const fresh = 1;\n\nexport const stale = 2;\n"
    ),
    "packages/core/src/index.ts": (
        'export { kept } from "./core.ts";\n'
        'export { fresh } from "./generated/api.ts";\n'
        f"{INDEX}"
    ),
    "exceptions.toml": (
        "[[exception]]\n"
        'path = "packages/core/src/generated/**"\n'
        'rule = "unused"\n'
        'reason = "a fixture"\n'
    ),
})


def test_an_unused_exception_drops_findings_only_in_its_path(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", files=GENERATED)
    unused = required(run.units, "unused")
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "ok", exceptions.findings
    assert unused.outcome == "FAIL"
    assert re.search(
        r"^spare +packages/core/src/core\.ts", unused.findings, re.MULTILINE
    )
    assert "stale" not in unused.findings


def with_unused_dev_dependency() -> str:
    path = FIXTURES / COMPLIANT / "packages/ui/package.json"
    used = '"@types/react": "19.3.0"'
    text = path.read_text()
    assert used in text
    return text.replace(used, f'{used},\n    "left-pad": "1.3.0"')


def test_an_unused_dev_dependency_fails_only_unused_tests(
    fixtures: Fixtures,
) -> None:
    files = {"packages/ui/package.json": with_unused_dev_dependency()}
    step = fixtures.check("step", files=files)
    assert required(step.units, "unused-tests").outcome == "FAIL"
    assert "left-pad" in required(step.units, "unused-tests").findings
    commit = fixtures.check("commit", files=files)
    assert required(commit.units, "unused").outcome == "ok", required(
        commit.units, "unused"
    ).findings


# Indented by tabs; oxfmt indents by two spaces.
TABBED = """export const double = (value: number): number => {
\treturn value * 2;
};
"""


def unsorted_package() -> str:
    path = FIXTURES / COMPLIANT / "packages/core/package.json"
    lines = path.read_text().splitlines(keepends=True)
    named = next(index for index, line in enumerate(lines) if '"name"' in line)
    private = lines.pop(named + 1)
    assert '"private"' in private
    lines.insert(named, private)
    return "".join(lines)


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("packages/core/src/tabbed.ts", TABBED),
        ("packages/core/package.json", unsorted_package()),
    ],
    ids=["misformatted-ts", "unsorted-package-json"],
)
def test_a_misformatted_file_fails_format_naming_it(
    fixtures: Fixtures, path: str, text: str
) -> None:
    run = fixtures.check("commit", unit="format", files={path: text})
    format_ = required(run.units, "format")
    assert format_.outcome == "FAIL"
    assert path in format_.findings


@pytest.mark.parametrize(
    "comment",
    ["// oxlint-disable-next-line no-magic-numbers", "/* eslint-disable */"],
    ids=["oxlint-disable-next-line", "eslint-disable"],
)
def test_a_lint_disable_comment_fails_exceptions(
    fixtures: Fixtures, comment: str
) -> None:
    suppressed = "packages/core/src/suppressed.ts"
    run = fixtures.check(
        "commit",
        unit="exceptions",
        files={suppressed: f"{comment}\nexport const suppressed = 1;\n"},
    )
    assert required(run.units, "exceptions").outcome == "FAIL"
    assert suppressed in required(run.units, "exceptions").findings


DEFERRED = """export const defer = (task: () => void): void => {
	queueMicrotask(task);
};
"""
STARTED = """export const start = (load: () => Promise<void>): void => {
	load();
};
"""
MASKED = """export const masked = (left: number, right: number): number => left & right;
"""


def test_a_break_of_each_kind_of_rule_fails_lint_naming_the_rule(
    fixtures: Fixtures,
) -> None:
    breaks = FrozenList((
        (
            "packages/core/src/deferred.ts",
            "eslint(no-restricted-globals)",
            DEFERRED,
        ),
        (
            "packages/core/src/started.ts",
            "typescript(no-floating-promises)",
            STARTED,
        ),
        ("packages/core/src/masked.ts", "eslint(no-bitwise)", MASKED),
    ))
    run = fixtures.check(
        "commit", unit="lint", files={path: text for path, _, text in breaks}
    )
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    assert required(run.units, "lint").summary == f"{len(breaks)} problems"
    for path, rule, _ in breaks:
        assert findings.count(rule) == 1, rule
        assert path in findings, path


STATEFUL = """let count = 0;

export const bump = (): number => {
	count += 1;
	return count;
};
"""
TIMED = """export const now = (): number => Date.now();
"""
COUNTED = """export class Counter {
	count = 0;
}
"""
LISTED = """export const first = (names: string[]): string | undefined => names[0];
"""


def test_a_break_of_each_standards_rule_fails_lint_naming_the_rule(
    fixtures: Fixtures,
) -> None:
    breaks = FrozenList((
        (
            "packages/core/src/stateful.ts",
            "standards(no-module-state)",
            STATEFUL,
        ),
        (
            "packages/core/src/counted.ts",
            "standards(readonly-members)",
            COUNTED,
        ),
        ("packages/core/src/listed.ts", "standards(readonly-types)", LISTED),
        ("packages/core/src/timed.ts", "eslint(no-restricted-globals)", TIMED),
    ))
    run = fixtures.check(
        "commit", unit="lint", files={path: text for path, _, text in breaks}
    )
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    for path, rule, _ in breaks:
        assert findings.count(rule) == 1, rule
        assert path in findings, path


PLAIN_CLASS = """export class Greeter {}
"""
# Max-classes-per-file holds each to its own file.
EFFECT_CLASSES = FrozenOrderedDict({
    "packages/shell/src/person.ts": (
        'import { Schema } from "effect";\n\n'
        'export class Person extends Schema.Class<Person>("Person")({\n'
        "\tname: Schema.String,\n"
        "}) {}\n"
    ),
    "packages/shell/src/missing.ts": (
        'import { Data } from "effect";\n\n'
        'export class Missing extends Data.TaggedError("Missing")<{\n'
        "\treadonly path: string;\n"
        "}> {}\n"
    ),
    "packages/shell/src/clock.ts": (
        'import { Context } from "effect";\n\n'
        "export class Clock extends Context.Service<\n"
        "\tClock,\n"
        "\t{ readonly now: number }\n"
        '>()("Clock") {}\n'
    ),
})


def test_a_plain_class_fails_lint_and_an_effect_class_passes(
    fixtures: Fixtures,
) -> None:
    plain = "packages/shell/src/greeter.ts"
    run = fixtures.check(
        "commit", unit="lint", files={plain: PLAIN_CLASS, **EFFECT_CLASSES}
    )
    findings = required(run.units, "lint").findings
    assert required(run.units, "lint").outcome == "FAIL"
    assert findings.count("standards(no-plain-class)") == 1
    assert plain in findings
    for path in EFFECT_CLASSES:
        assert path not in findings, findings


NEGATED = """export const negated = (value: boolean): boolean => !value;
"""
BOOLEAN_ASSERTIONS = """import { describe, expect, it } from "@effect/vitest";
import { negated } from "./negated.ts";

describe(negated, () => {
  it("negates false", () => {
    expect.hasAssertions();
    expect(negated(false)).toBe(true);
  });

  it("negates true", () => {
    expect.hasAssertions();
    expect(negated(true)).toBe(false);
  });
});
"""


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "loose"])
def test_boolean_assertions_require_strict_matchers(
    fixtures: Fixtures, *, strict: bool
) -> None:
    source = (
        BOOLEAN_ASSERTIONS
        if strict
        else BOOLEAN_ASSERTIONS.replace("toBe(true)", "toBeTruthy()").replace(
            "toBe(false)", "toBeFalsy()"
        )
    )
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            "packages/core/src/negated.ts": NEGATED,
            "packages/core/src/negated.test.ts": source,
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == ("ok" if strict else "FAIL"), lint.findings
    if not strict:
        assert (
            lint.findings.count("vitest(prefer-strict-boolean-matchers)") == 2
        )


TAGGED = """interface Tagged {
  readonly _tag: string;
}

export const tag = (value: Tagged): string => value._tag;
"""


def test_only_the_effect_discriminator_allows_a_leading_underscore(
    fixtures: Fixtures,
) -> None:
    allowed = "packages/core/src/tagged.ts"
    refused = "packages/core/src/private.ts"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={allowed: TAGGED, refused: TAGGED.replace("_tag", "_private")},
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert lint.findings.count("eslint(no-underscore-dangle)") == 1
    assert refused in lint.findings
    assert allowed not in lint.findings


ADAPTED = """import { Effect } from "effect";

export const adapted = (
  load: (name: string) => Promise<string>,
  name: string,
): Effect.Effect<string, string> =>
  Effect.tryPromise({ catch: () => "unloaded", try: () => load(name) });
"""
COMBINED = """import { Effect } from "effect";

const trimmed = (value: string): Effect.Effect<string> =>
  Effect.map(Effect.succeed(value), (text) => text.trim());

const each = (
  values: ReadonlyArray<string>,
): Effect.Effect<ReadonlyArray<string>> =>
  Effect.forEach(values, (value) => Effect.succeed(value.trim()));

export { each, trimmed };
"""
ENTRY_CALL = """import { Effect } from "effect";

Effect.runSync(Effect.void);
"""


def test_effect_adapters_combinators_and_entry_calls_pass_lint(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            "packages/shell/src/adapted.ts": ADAPTED,
            "packages/shell/src/combined.ts": COMBINED,
            "packages/shell/src/entry.ts": ENTRY_CALL,
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings


def test_test_file_top_level_calls_still_require_a_hook(
    fixtures: Fixtures,
) -> None:
    paths = FrozenList((
        "packages/shell/src/entry.test.ts",
        "packages/shell/test/entry.ts",
    ))
    run = fixtures.check(
        "commit", unit="lint", files=dict.fromkeys(paths, ENTRY_CALL)
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert lint.findings.count("vitest(require-hook)") == len(paths)
    for path in paths:
        assert path in lint.findings


HOOKED = """import type { ReactElement } from "react";
import { useState } from "react";

interface Shown {
	readonly shown: boolean;
}

export const Hooked = (props: Shown): ReactElement | undefined => {
	if (props.shown) {
		const [label] = useState("shown");
		return <p>{label}</p>;
	}
	return undefined;
};
"""
PICTURED = """import type { ReactElement } from "react";

const source = "ada.png";

export const Pictured = (): ReactElement => <img src={source} />;
"""
INDEXED = """import type { ReactElement } from "react";

interface Names {
	readonly names: ReadonlyArray<string>;
}

export const Indexed = (props: Names): ReactElement => (
	<ul>
		{props.names.map((name, index) => (
			<li key={index}>{name}</li>
		))}
	</ul>
);
"""
PRESSED = """import type { ReactElement } from "react";

interface Presses {
	readonly onPress: () => void;
}

export const Pressed = (props: Presses): ReactElement => {
	const press = (): void => {
		props.onPress();
	};
	return <button onClick={press} type="button" />;
};
"""


def test_a_break_of_each_react_and_jsx_plugin_fails_lint_naming_the_rule(
    fixtures: Fixtures,
) -> None:
    # Rules-of-hooks prints under react-hooks, though configured under react.
    # No-array-index-key is a perf rule of react that cloudflare doesn't enable.
    breaks = FrozenList((
        ("packages/core/src/hooked.tsx", "react-hooks(rules-of-hooks)", HOOKED),
        ("packages/core/src/pictured.tsx", "jsx-a11y(alt-text)", PICTURED),
        ("packages/core/src/indexed.tsx", "react(no-array-index-key)", INDEXED),
        (
            "packages/core/src/pressed.tsx",
            "react-perf(jsx-no-new-function-as-prop)",
            PRESSED,
        ),
    ))
    run = fixtures.check(
        "commit", unit="lint", files={path: text for path, _, text in breaks}
    )
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    for path, rule, _ in breaks:
        assert findings.count(rule) == 1, rule
        assert path in findings, path


FLOATING = """import { Console } from "effect";

export const start = (): void => {
  Console.log("started");
};
"""
MISTYPED = """export const count: number = "one";
"""


@pytest.mark.parametrize(
    ("path", "text", "diagnostic"),
    [
        ("packages/shell/src/floating.ts", FLOATING, "error TS377001"),
        ("packages/core/src/mistyped.ts", MISTYPED, "error TS2322"),
    ],
    ids=["floating-effect", "plain-type-error"],
)
def test_a_floating_effect_or_a_type_error_fails_types(
    fixtures: Fixtures, path: str, text: str, diagnostic: str
) -> None:
    run = fixtures.check("commit", unit="types", files={path: text})
    types = required(run.units, "types")
    assert types.outcome == "FAIL"
    assert f"{path}(" in types.findings
    assert diagnostic in types.findings


def test_lint_and_types_use_the_standard_compiler_options(
    fixtures: Fixtures,
) -> None:
    source = "packages/core/src/indexed.ts"
    run = fixtures.check(
        "commit",
        unit="lint,types",
        files={
            "tsconfig.json": """{
  // The project compiler option is overridden by the standard's config.
  "extends": "./tsconfig.base.json",
  "compilerOptions": { "strict": true, "noUncheckedIndexedAccess": false },
  "include": ["packages/*/src", "packages/*/main.ts"],
}
""",
            "oxlint.config.ts": EXTENDING.replace(
                "{rules}", '{ "typescript/no-unnecessary-condition": "error" }'
            ),
            source: """const present = (values: ReadonlyArray<string>, index: number): boolean =>
  values[index] !== undefined;
const first = (values: ReadonlyArray<string>, index: number): string => values[index];
export { first, present };
""",
            "packages/shell/src/floating.ts": FLOATING,
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings
    types = required(run.units, "types")
    assert types.outcome == "FAIL"
    assert re.search(rf"{re.escape(source)}\(.*error TS2322", types.findings)
    assert types.findings.count("error TS377001") == 1


def test_root_members_take_precedence_over_nearer_compiler_configs(
    fixtures: Fixtures,
) -> None:
    root_source = "packages/core/src/indexed.ts"
    shared_source = "packages/core/shared/values.ts"
    separate_source = "packages/core/separate/indexed.ts"
    project = fixtures.project(
        COMPLIANT,
        {
            "tsconfig.json": """{
  "extends": "./tsconfig.base.json",
  "compilerOptions": {
    "strict": true,
    "paths": { "#values": ["./packages/core/shared/values.ts"] }
  },
  "include": ["packages/*/src", "packages/*/main.ts"]
}
""",
            "packages/core/tsconfig.json": """{
  "extends": "../../tsconfig.json",
  "compilerOptions": { "noUncheckedIndexedAccess": false },
  "include": ["src", "shared", "separate"]
}
""",
            "oxlint.config.ts": EXTENDING.replace(
                "{rules}", '{ "typescript/no-unnecessary-condition": "error" }'
            ),
            "packages/core/src/tsconfig.json": (
                '{"extends":"../tsconfig.json", "include":["."]}'
            ),
            shared_source: """type Values = ReadonlyArray<string>;

const shared = (values: Values, index: number): boolean =>
  values[index] !== undefined;

export type { Values };
export { shared };
""",
            root_source: """import type { Values } from "#values";

const present = (values: Values, index: number): boolean =>
  values[index] !== undefined;
const first = (values: Values, index: number): string => values[index];

export { first, present };
""",
            separate_source: """import type { Values } from "#values";

export const present = (values: Values, index: number): boolean =>
  values[index] !== undefined;
""",
        },
    )
    run = fixtures.run("commit", project, "--checks=lint,types", "--no-cache")
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert f"{separate_source}:4:3:" in lint.findings
    assert "typescript(no-unnecessary-condition)" in lint.findings
    assert f"{root_source}:" not in lint.findings
    assert f"{shared_source}:" not in lint.findings
    types = required(run.units, "types")
    assert types.outcome == "FAIL"
    assert re.search(
        rf"{re.escape(root_source)}\(.*error TS2322", types.findings
    )
    assert f"{separate_source}(" not in types.findings
    assert "error TS2307" not in types.findings
    assert not git(project, "diff", "--name-only")


# Typescript/require-await accepts an async function that returns a promise
# without awaiting it. Eslint's require-await, which doesn't, is off.
RETURNED = """export const returned = async (
	load: () => Promise<number>,
): Promise<number> => load();
"""


def test_an_async_function_returning_a_promise_unawaited_only_reports_the_async_ban(
    fixtures: Fixtures,
) -> None:
    returned = "packages/core/src/returned.ts"
    run = fixtures.check("commit", unit="lint", files={returned: RETURNED})
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert returned in lint.findings
    assert "oxc(no-async-await)" in lint.findings
    assert "require-await" not in lint.findings


# A scoped plugin's rule, such as @nkzw's, is printed as `@nkzw(rule)`.
OWNED = """import { Data } from "effect";

class Missing extends Data.TaggedError("Missing")<{
	readonly path: string;
}> {}

export const owned = (value: unknown): boolean => value instanceof Missing;
"""


@pytest.mark.parametrize(
    ("rule", "finding", "text"),
    [
        ("lint/eslint/no-bitwise", "eslint(no-bitwise)", MASKED),
        ("lint/@nkzw/no-instanceof", "@nkzw(no-instanceof)", OWNED),
    ],
    ids=["plugin", "scoped-plugin"],
)
def test_an_exception_clears_its_rule_in_its_file_alone(
    fixtures: Fixtures, rule: str, finding: str, text: str
) -> None:
    excepted = "packages/core/src/excepted.ts"
    unexcepted = "packages/core/src/unexcepted.ts"
    run = fixtures.check(
        "commit",
        files={
            "exceptions.toml": (
                "[[exception]]\n"
                f'path = "{excepted}"\n'
                f'rule = "{rule}"\n'
                'reason = "a fixture"\n'
            ),
            excepted: text,
            unexcepted: text,
        },
    )
    lint = required(run.units, "lint")
    findings = lint.findings
    assert required(run.units, "exceptions").outcome == "ok"
    assert lint.outcome == "FAIL"
    assert findings.count(finding) == 1
    assert unexcepted in findings
    assert excepted not in findings


# A property test's runs in the mode the run is in: Arbitrary takes them
# from vitest.config.ts through vitest.setup.ts.
RUNS = """import { expect, it } from "@effect/vitest";
import { Arbitrary, Effect, Schema } from "effect";

const runs = Effect.map(
	Arbitrary.checkEffect(Arbitrary.schema(Schema.Number), () => true),
	(result) => (result._tag === "Passed" ? result.runs : 0),
);

it.effect("checks {fast} cases", () =>
	Effect.map(runs, (count) => {
		expect(count).toBe({fast});
	}),
);

it.effect(
	"checks {slow} cases when slow",
	() =>
		Effect.map(runs, (count) => {
			expect(count).toBe({slow});
		}),
	{ tags: ["slow"] },
);
"""


OWN_VITEST = FrozenOrderedDict(
    (name, (TYPESCRIPT / name).read_text())
    for name in ("vitest.config.ts", "vitest.setup.ts")
)


@pytest.mark.parametrize(
    "own", [NO_FILES, OWN_VITEST], ids=["standard-config", "own-config"]
)
def test_step_runs_the_tests_fast_and_skips_the_slow_ones(
    fixtures: Fixtures, own: Mapping[str, str]
) -> None:
    run = fixtures.check(
        "step",
        unit="test",
        files={
            **own,
            "packages/core/src/runs.test.ts": RUNS.replace(
                "{fast}", "10"
            ).replace("{slow}", "1000"),
        },
    )
    test = required(run.units, "test")
    assert test.outcome == "ok", test.findings
    assert "checks 10 cases" in test.findings
    summary, _, slowest = test.summary.partition("; slowest tests: ")
    assert "1 skipped" in summary
    assert "checks 10 cases" in slowest
    assert "checks 1000 cases when slow" not in slowest
    assert "Coverage report" not in test.findings


# A property test of the mutated module, which Stryker's vitest runner runs,
# passing in the standard's full (1000) and mutation (10) modes alone: on
# vitest's defaults, Arbitrary runs fast-check's 100.
MUTATED_RUNS = """import { expect, it } from "@effect/vitest";
import { Arbitrary, Effect, Schema } from "effect";
import { greet } from "./index.ts";

const runs = Effect.map(
	Arbitrary.checkEffect(Arbitrary.schema(Schema.String), (name) =>
		greet({ name }).endsWith(name),
	),
	(result) => (result._tag === "Passed" ? result.runs : 0),
);

it.effect("checks the cases of a mode of the standard", () =>
	Effect.map(runs, (count) => {
		expect([10, 1000]).toContain(count);
	}),
);
"""


def test_release_runs_the_tests_in_full_with_coverage_and_mutation(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "release",
        files={
            "packages/core/src/runs.test.ts": RUNS.replace(
                "{fast}", "1000"
            ).replace("{slow}", "1000"),
            "packages/core/src/modes.test.ts": MUTATED_RUNS,
        },
    )
    test = required(run.units, "test-release")
    assert test.outcome == "ok", test.findings
    assert "checks 1000 cases when slow" in test.findings
    summary, _, slowest = test.summary.partition("; slowest tests: ")
    assert "skipped" not in summary
    assert "checks 1000 cases when slow" in slowest
    assert "Coverage report from v8" in test.findings
    mutation = required(run.units, "mutation")
    assert mutation.outcome == "ok", mutation.findings
    assert "vitest test runner" in mutation.findings


@pytest.mark.parametrize(
    "case", ["covered", "uncovered", "excepted", "no-mutants"]
)
def test_release_enforces_the_fallback_stryker_threshold(
    fixtures: Fixtures, case: str
) -> None:
    path = "packages/core/src/uncovered.ts"
    source = (
        "export type Name = string;\n"
        if case == "no-mutants"
        else "export const empty = (text: string) => text.length === 0;\n"
    )
    files = {path: source} if case != "covered" else {}
    if case in {"excepted", "no-mutants"}:
        files = {**files, "exceptions.toml": entry(path, "mutation")}
    project = fixtures.project(COMPLIANT, files)
    _ = git(project, "rm", "-q", "stryker.config.json")
    run = fixtures.run("release", project, "--checks=mutation")
    mutation = required(run.units, "mutation")
    fails = case in {"uncovered", "no-mutants"}
    assert mutation.outcome == ("FAIL" if fails else "ok"), mutation.findings
    assert run.status == int(fails)
    threshold = (
        "breaking threshold 100"
        if case == "uncovered"
        else "break threshold 100"
    )
    assert threshold in mutation.findings
    if case == "no-mutants":
        assert (
            f"exceptions.toml ({path}, mutation): matches no finding"
            in mutation.findings
        )


JS_MUTATION_CONFIG = """import base from "./mutation-options.json" with { type: "json" };

export default {
	...base,
	mutate: ["packages/core/src/index.ts", "packages/shell/src/greeting.ts"],
};
"""


@pytest.mark.parametrize("extension", ["mjs", "json"])
def test_mutation_preserves_configured_globs_and_excludes_the_shell(
    fixtures: Fixtures, extension: str
) -> None:
    base = (TYPESCRIPT / "stryker.config.json").read_text()
    options = decode_json(base, dict[str, JsonValue])
    json_config = json.dumps({
        **options,
        "mutate": [
            "{packages/core/src/index.ts,packages/shell/src/greeting.ts}"
        ],
    })
    config = JS_MUTATION_CONFIG if extension == "mjs" else json_config
    project = fixtures.project(
        COMPLIANT,
        {
            f"stryker.conf.{extension}": config,
            "mutation-options.json": base,
            "packages/core/src/unselected.ts": (
                "export const unselected = (text: string): string => text.trim();\n"
            ),
            "vitest.config.ts": (TYPESCRIPT / "vitest.config.ts").read_text(),
            "vitest.setup.ts": (TYPESCRIPT / "vitest.setup.ts").read_text(),
        },
    )
    _ = git(project, "rm", "-q", "stryker.config.json")
    done = fixtures.done("release", project, "--checks=mutation")
    mutation = required(checked(done.returncode, done.stdout).units, "mutation")
    assert mutation.outcome == "ok", mutation.findings
    assert re.search(
        r"Found 1 of \d+ file\(s\) to be mutated", mutation.findings
    )


TESTED = """import { greet } from "./index.ts";
import { expect, {name} } from "{module}";

{name}("greets", () => {
	expect(greet({ name: "Ada" })).toBe("Hello, Ada");
});
"""


@pytest.mark.parametrize(
    ("name", "module", "rule"),
    [
        ("test", "@effect/vitest", "vitest(consistent-test-it)"),
        ("it", "node:test", "vitest(no-import-node-test)"),
    ],
    ids=["test", "node:test"],
)
def test_a_test_not_on_it_of_effect_vitest_fails_lint(
    fixtures: Fixtures, name: str, module: str, rule: str
) -> None:
    tested = "packages/core/src/tested.test.ts"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            tested: TESTED.replace("{name}", name).replace("{module}", module)
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert rule in lint.findings
    assert tested in lint.findings


EXTENDING = """import standard from "#standards/oxlint";

const config = {
	extends: [standard],
	rules: {rules},
} as const;

export default config;
"""


@pytest.mark.parametrize(
    ("config", "rule"),
    [
        (
            EXTENDING.replace("{rules}", '{ "no-bitwise": "off" }'),
            "drift:rules.eslint/no-bitwise",
        ),
        (
            'export default { rules: { "no-bitwise": "error" } };\n',
            "drift:extends",
        ),
        (
            """import standard from "#standards/oxlint";
const different = { extends: [standard] };
export default { rules: different.extends[0].rules };
""",
            "drift:extends",
        ),
    ],
    ids=["rule-off", "not-extending", "mentions-standard"],
)
def test_a_weaker_oxlint_config_drifts(
    fixtures: Fixtures, config: str, rule: str
) -> None:
    run = fixtures.check(
        "commit", unit="exceptions", files={"oxlint.config.ts": config}
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert rule in exceptions.findings


def test_an_oxlint_config_turning_an_extra_rule_on_passes(
    fixtures: Fixtures,
) -> None:
    extra = EXTENDING.replace("{rules}", '{ "no-unreachable-loop": "error" }')
    run = fixtures.check("commit", files={"oxlint.config.ts": extra})
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "ok", exceptions.findings
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings


def test_an_exception_named_as_oxlint_prints_the_rule_clears_it(
    fixtures: Fixtures,
) -> None:
    hooked = "packages/core/src/hooked.tsx"
    run = fixtures.check(
        "commit",
        files={
            "exceptions.toml": (
                "[[exception]]\n"
                f'path = "{hooked}"\n'
                'rule = "lint/react-hooks/rules-of-hooks"\n'
                'reason = "a fixture"\n'
            ),
            hooked: HOOKED,
        },
    )
    # The break also breaks react's own hooks rules, which stay.
    assert required(run.units, "exceptions").outcome == "ok"
    assert hooked in required(run.units, "lint").findings
    assert (
        "react-hooks(rules-of-hooks)"
        not in required(run.units, "lint").findings
    )


LAYERS = FrozenList(("core", "shell", "ui"))
# ADR 0004's bans, each a file with its one break and the rule that reports it.
AWAITED = """export const awaited = async (load: () => Promise<string>): Promise<string> => {
	const loaded = await load();
	return loaded;
};
"""
PROMISED = """export const promised = (value: string): Promise<string> =>
	new Promise((resolve) => {
		resolve(value);
	});
"""
CHAINED = """export const chained = (load: () => Promise<string>): Promise<string> =>
	load().then((loaded) => loaded.trim());
"""
THROWN = """export const thrown = (reason: string): never => {
	throw new Error(reason);
};
"""
TRIED = """export const tried = (run: () => string, fallback: string): string => {
	try {
		return run();
	} catch {
		return fallback;
	}
};
"""
PARSED = """export const parsed = (text: string): boolean =>
	typeof JSON.parse(text) === "string";
"""
LOGGED = """export const logged = (text: string): void => {
	console.log(text);
};
"""
BANS = FrozenOrderedDict({
    "awaited": ("oxc(no-async-await)", AWAITED),
    "promised": ("promise(avoid-new)", PROMISED),
    "chained": ("eslint(no-restricted-properties)", CHAINED),
    "thrown": ("standards(no-throw)", THROWN),
    "tried": ("standards(no-try)", TRIED),
    "parsed": ("standards(no-untyped-json)", PARSED),
    "dated": ("eslint(no-restricted-globals)", TIMED),
    "rolled": (
        "eslint(no-restricted-properties)",
        "export const rolled = (): number => Math.random();\n",
    ),
    "identified": (
        "eslint(no-restricted-globals)",
        "export const identified = (): string => crypto.randomUUID();\n",
    ),
    "timed": (
        "eslint(no-restricted-globals)",
        "export const timed = (): number => performance.now();\n",
    ),
    "logged": ("eslint(no-console)", LOGGED),
})
# Effect's own bridge, clock and randomness.
EFFECTFUL = """import { Clock, Effect, Random } from "effect";

const loaded = (load: () => Promise<string>): Effect.Effect<string, string> =>
	Effect.tryPromise({ catch: () => "unloaded", try: load });
const stamped: Effect.Effect<number> = Clock.currentTimeMillis;
const rolled: Effect.Effect<number> = Random.next;

export { loaded, rolled, stamped };
"""


def test_each_ban_fails_lint_in_every_layer_with_one_finding(
    fixtures: Fixtures,
) -> None:
    banned = FrozenOrderedDict(
        (f"packages/{layer}/src/{name}.ts", (rule, text))
        for layer in LAYERS
        for name, (rule, text) in BANS.items()
    )
    run = fixtures.check(
        "commit",
        unit="lint",
        files={path: text for path, (_, text) in banned.items()},
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    for path, (rule, _) in banned.items():
        found = FrozenList(
            line for line in lint.findings.splitlines() if f"{path}:" in line
        )
        assert len(found) == 1, (path, found)
        assert rule in lint.findings, rule


def test_effect_try_promise_clock_and_random_pass_lint(
    fixtures: Fixtures,
) -> None:
    # The core imports no Effect module, by its layer's import override.
    effectful = FrozenList(
        f"packages/{layer}/src/effectful.ts" for layer in ("shell", "ui")
    )
    run = fixtures.check(
        "commit", unit="lint", files=dict.fromkeys(effectful, EFFECTFUL)
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings
    for path in effectful:
        assert path not in lint.findings, path


NODE_IMPORTS = FrozenOrderedDict({
    "packages/core/src/read.ts": (
        'import { readFileSync } from "node:fs";\n\n'
        "export const read = (path: string): string =>"
        ' readFileSync(path, "utf8");\n'
    ),
    "paths.config.ts": (
        'import { join } from "node:path";\n\n'
        'export default join("packages", "core");\n'
    ),
    "packages/core/src/tested.test.ts": TESTED.replace("{name}", "it").replace(
        "{module}", "node:test"
    ),
})


def test_a_node_import_fails_lint_in_source_config_and_test_files(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", unit="lint", files=NODE_IMPORTS)
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    assert findings.count("import(no-nodejs-modules)") == len(NODE_IMPORTS)
    for path in NODE_IMPORTS:
        assert path in findings, path


def test_a_core_purity_exception_cannot_allow_a_node_import(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/read.ts"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            path: required(NODE_IMPORTS, path).replace("node:fs", "fs"),
            "exceptions.toml": (
                f'[[exception]]\npath = "{path}"\nrule = "purity:fs"\n'
                'reason = "a fixture"\n'
            ),
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert "import(no-nodejs-modules)" in lint.findings
    assert path in lint.findings


def importing(module: str) -> str:
    return f'import {{ greet }} from "{module}";\n\nexport const greeting = greet;\n'


CROSSINGS = FrozenOrderedDict({
    "packages/core/src/crossing.ts": "@fixture/shell",
    "packages/ui/src/crossing.ts": "@fixture/shell",
    "packages/shell/src/crossing.ts": "@fixture/ui",
})


def test_a_layer_crossing_fails_lint_naming_the_import(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit",
        unit="lint",
        files={path: importing(module) for path, module in CROSSINGS.items()},
    )
    findings = required(run.units, "lint").findings
    assert required(run.units, "lint").outcome == "FAIL"
    assert findings.count("'@fixture/shell' import is restricted") == 2
    assert findings.count("'@fixture/ui' import is restricted") == 1
    for path in CROSSINGS:
        assert path in findings, path


def test_a_local_import_respects_the_targets_nearest_package(
    fixtures: Fixtures,
) -> None:
    runs = fixtures.check(
        "commit",
        unit="lint",
        files={
            "crossing.ts": (
                'import { shellValue } from "./packages/shell/src/boundary.ts";\n'
                "\nexport const value = shellValue + shellValue;\n"
            ),
            "redundant.ts": (
                'import { shellValue } from "././packages/shell/src/boundary.ts";\n'
                "\nexport const value = shellValue + shellValue;\n"
            ),
            "parent.ts": (
                'import { shellValue } from "./packages/core/../shell/src/boundary.ts";\n'
                "\nexport const value = shellValue + shellValue;\n"
            ),
            "allowed.ts": (
                'import { contract } from "./packages/shell/contract/src/index.ts";\n'
                "\nexport const value = contract + contract;\n"
            ),
            "packages/shell/src/boundary.ts": 'export const shellValue = "shell";\n',
            "packages/shell/contract/package.json": (
                '{"name":"@fixture/contract","type":"module","standards":{"layer":"core"}}\n'
            ),
            "packages/shell/contract/src/index.ts": 'export const contract = "core";\n',
        },
    )
    lint = required(runs.units, "lint")
    assert lint.outcome == "FAIL"
    assert "allowed.ts:" not in lint.findings
    restrictions = FrozenList(
        sorted(
            line
            for line in lint.findings.splitlines()
            if "eslint(no-restricted-imports)" in line
        )
    )
    assert restrictions == (
        "crossing.ts:1:1: './packages/shell/src/boundary.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        "parent.ts:1:1: './packages/core/../shell/src/boundary.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        "redundant.ts:1:1: '././packages/shell/src/boundary.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
    )


PROJECT_IMPORTS = """import standard from "#standards/oxlint";

export default {
	extends: [standard],
	overrides: [
		{
			files: ["**/packages/core/src/per-file.ts"],
			rules: {
				"no-restricted-imports": [
					"warn",
					{ paths: ["./index.ts"] },
				],
			},
		},
	],
	rules: {
		"no-restricted-imports": [
			"error",
			{
				paths: ["./index.ts"],
				patterns: [{ group: ["./private-*"] }],
			},
		],
	},
} as const;
"""


def test_layer_import_rules_keep_the_consumers_import_restrictions(
    fixtures: Fixtures,
) -> None:
    folder = "packages/core/src"
    excepted = f"{folder}/allowed.ts"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            "oxlint.config.ts": PROJECT_IMPORTS,
            f"{folder}/path.ts": importing("./index.ts"),
            f"{folder}/pattern.ts": importing("./private-greeting.ts"),
            f"{folder}/private-greeting.ts": importing("./index.ts"),
            f"{folder}/per-file.ts": importing("./index.ts"),
            f"{folder}/crossing.ts": importing("@fixture/shell"),
            excepted: importing("./index.ts") + 'import "@fixture/shell";\n',
            "exceptions.toml": (
                "[[exception]]\n"
                f'path = "{excepted}"\n'
                'rule = "lint/eslint/no-restricted-imports"\n'
                'reason = "a fixture"\n'
            ),
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    restrictions = FrozenOrderedSet(
        line
        for line in lint.findings.splitlines()
        if "eslint(no-restricted-imports)" in line
    )
    assert restrictions == FrozenOrderedSet((
        f"{folder}/index.test.ts:1:1: './index.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        f"{folder}/path.ts:1:1: './index.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        f"{folder}/private-greeting.ts:1:1: './index.ts' import is restricted from being used. [Error/eslint(no-restricted-imports)]",
        f"{folder}/pattern.ts:1:1: './private-greeting.ts' import is restricted from being used by a pattern. [Error/eslint(no-restricted-imports)]",
        f"{folder}/per-file.ts:1:1: './index.ts' import is restricted from being used. [Warning/eslint(no-restricted-imports)]",
        f"{folder}/crossing.ts:1:1: '@fixture/shell' import is restricted from being used by a pattern. [Error/eslint(no-restricted-imports)]",
    ))


EFFECT_MODULE = """import { succeed } from "effect/Effect";

export const one = succeed(1);
"""
HASHED = """import { empty } from "effect/HashMap";

export const none = empty<string, number>();
"""
REACTED = """import { version } from "react";

export const reactVersion: string = version;
"""


def test_a_core_import_beyond_its_allowlist_fails_lint_unless_excepted(
    fixtures: Fixtures,
) -> None:
    excepted = "packages/core/src/excepted.ts"
    unexcepted = "packages/core/src/unexcepted.ts"
    run = fixtures.check(
        "commit",
        files={
            "exceptions.toml": (
                "[[exception]]\n"
                f'path = "{excepted}"\n'
                'rule = "purity:react"\n'
                'reason = "a fixture"\n'
            ),
            "packages/core/src/effectful.ts": EFFECT_MODULE,
            "packages/core/src/hashed.ts": HASHED,
            excepted: REACTED,
            unexcepted: REACTED,
        },
    )
    findings = required(run.units, "lint").findings
    assert required(run.units, "exceptions").outcome == "ok", required(
        run.units, "exceptions"
    )
    assert required(run.units, "lint").outcome == "FAIL"
    assert findings.count("'effect/Effect' import is restricted") == 1
    assert findings.count("'effect/HashMap' import is restricted") == 1
    assert findings.count("'react' import is restricted") == 1
    assert unexcepted in findings
    assert excepted not in findings


SUBPATH = """import { greet } from "{module}";

export const {name} = (name: string): string => greet(name);
"""


EXPORTED = '"exports": "./src/index.ts",\n'
IMPORTS = """  "imports": {
    "#greet": "./src/internal/greet.ts",
    "#internal/*": "./src/internal/*"
  },
"""


def test_a_core_file_may_import_its_packages_own_subpaths(
    fixtures: Fixtures,
) -> None:
    manifest = FIXTURES / COMPLIANT / "packages/core/package.json"
    imported = manifest.read_text().replace(EXPORTED, EXPORTED + IMPORTS)
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            "packages/core/package.json": imported,
            "packages/core/src/internal/greet.ts": (
                "export const greet = (name: string): string => `Hi, ${name}`;\n"
            ),
            "packages/core/src/named.ts": SUBPATH.replace(
                "{module}", "#greet"
            ).replace("{name}", "named"),
            "packages/core/src/subpath.ts": SUBPATH.replace(
                "{module}", "#internal/greet.ts"
            ).replace("{name}", "subpath"),
        },
    )
    assert required(run.units, "lint").outcome == "ok", required(
        run.units, "lint"
    )


def component(name: str, imports: str, body: str) -> str:
    return (
        'import type { ReactElement } from "react";\n'
        f"{imports}\n"
        f"export const {name} = (): ReactElement => {body};\n"
    )


EFFECTED = """import type { ReactElement } from "react";
import { {hook} } from "react";

interface Shown {
	readonly onShow: () => void;
}

export const {name} = ({ onShow }: Shown): ReactElement => {
	{hook}(() => {
		onShow();
	}, [onShow]);
	return <p />;
};
"""
# Each break of the UI's bans, with the rule that reports it.
UI_BANS = FrozenOrderedDict({
    "packages/ui/src/effected.tsx": (
        "eslint(no-restricted-imports)",
        EFFECTED.replace("{hook}", "useEffect").replace("{name}", "Effected"),
    ),
    "packages/ui/src/laid.tsx": (
        "eslint(no-restricted-imports)",
        EFFECTED.replace("{hook}", "useLayoutEffect").replace("{name}", "Laid"),
    ),
    "packages/ui/src/windowed.tsx": (
        "eslint(no-restricted-globals)",
        component("Windowed", "", "<p>{window.name}</p>"),
    ),
    "packages/ui/src/documented.tsx": (
        "eslint(no-restricted-globals)",
        component("Documented", "", "<p>{document.title}</p>"),
    ),
    "packages/ui/src/stored.tsx": (
        "eslint(no-restricted-globals)",
        component("Stored", "", '<p>{localStorage.getItem("name")}</p>'),
    ),
    "packages/ui/src/reached.tsx": (
        "eslint(no-restricted-properties)",
        component("Reached", "", "<p>{globalThis.document.title}</p>"),
    ),
})
TOGGLED = """import { useCallback, useState } from "react";
import { AsyncResult } from "effect/reactivity";
import type { ReactElement } from "react";
import { greeting } from "./greeting.ts";
import { useAtomValue } from "@effect/atom-react";

export const Toggled = (): ReactElement => {
	const [hidden, setHidden] = useState(false);
	const hide = useCallback(() => {
		setHidden(true);
	}, []);
	return (
		<button hidden={hidden} onClick={hide} type="button">
			{AsyncResult.getOrElse(useAtomValue(greeting), () => "")}
		</button>
	);
};
"""


def test_a_component_with_an_effect_hook_or_a_browser_global_fails_lint(
    fixtures: Fixtures,
) -> None:
    toggled = "packages/ui/src/toggled.tsx"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            toggled: TOGGLED,
            **{path: text for path, (_, text) in UI_BANS.items()},
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    for path, (rule, _) in UI_BANS.items():
        found = FrozenList(
            line for line in lint.findings.splitlines() if f"{path}:" in line
        )
        assert len(found) == 1, (path, found)
        (finding,) = found
        assert rule in finding, (rule, finding)
    assert toggled not in lint.findings, lint.findings


SPELLED = """{imported}
import type { ReactElement } from "react";

interface Shown {
	readonly onShow: () => void;
}

export const {name} = ({ onShow }: Shown): ReactElement => {
	React.{hook}(() => {
		onShow();
	}, [onShow]);
	return <p />;
};
"""
# An effect hook read off React's default or namespace import.
SPELLED_HOOKS = FrozenOrderedDict({
    "packages/ui/src/defaulted.tsx": SPELLED
    .replace("{imported}", 'import React from "react";')
    .replace("{name}", "Defaulted")
    .replace("{hook}", "useEffect"),
    "packages/ui/src/spaced.tsx": SPELLED
    .replace("{imported}", 'import * as React from "react";')
    .replace("{name}", "Spaced")
    .replace("{hook}", "useLayoutEffect"),
    "packages/ui/src/renamed.tsx": SPELLED
    .replace("{imported}", 'import ReactAlias from "react";')
    .replace("React.{hook}", "ReactAlias.useEffect")
    .replace("{name}", "Renamed"),
    "packages/ui/src/namespaced.tsx": SPELLED
    .replace("{imported}", 'import * as ReactAlias from "react";')
    .replace("React.{hook}", 'ReactAlias["useLayoutEffect"]')
    .replace("{name}", "Namespaced"),
})


def test_an_effect_hook_read_off_the_react_import_fails_lint(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", unit="lint", files=SPELLED_HOOKS)
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    for path in SPELLED_HOOKS:
        found = FrozenList(
            line
            for line in lint.findings.splitlines()
            if f"{path}:" in line and "standards(no-react-effect-hook)" in line
        )
        assert len(found) == 1, (path, lint.findings)


ALLOWED_REACT = """import ReactAlias from "react";

export const fragment = ReactAlias.Fragment;
"""

SHADOWED_REACT = """import React from "react";

interface Local {
  readonly useEffect: string;
}

export const fragment = React.Fragment;
export const label = (React: Local): string => React.useEffect;
"""


def test_an_allowed_react_member_or_a_shadow_is_not_an_effect_hook(
    fixtures: Fixtures,
) -> None:
    allowed = "packages/ui/src/allowed.ts"
    shadowed = "packages/ui/src/shadowed.ts"
    outside_ui = "packages/shell/src/member.tsx"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            allowed: ALLOWED_REACT,
            shadowed: SHADOWED_REACT,
            outside_ui: required(
                SPELLED_HOOKS, "packages/ui/src/defaulted.tsx"
            ),
        },
    )
    lint = required(run.units, "lint")
    assert "standards(no-react-effect-hook)" not in lint.findings
    assert allowed not in lint.findings


# The bans of every layer that the UI's own restricted globals and
# properties must keep.
EVERYWHERE = FrozenOrderedDict({
    "fetched.ts": (
        "eslint(no-restricted-globals)",
        'export const fetched = (): Promise<Response> => fetch("/");\n',
    ),
    "waited.ts": (
        "eslint(no-restricted-globals)",
        "export const waited: string = typeof setTimeout;\n",
    ),
    "argued.ts": (
        "eslint(no-restricted-globals)",
        "export const argued = (): string => process.title;\n",
    ),
    "reached.ts": (
        "eslint(no-restricted-properties)",
        'export const reached = (): Promise<Response> =>\n\tglobalThis.fetch("/");\n',
    ),
    "stamped.ts": (
        "eslint(no-restricted-properties)",
        "export const stamped = (): number => globalThis.Date.now();\n",
    ),
})


def test_the_bans_of_every_layer_still_fail_lint_in_the_ui(
    fixtures: Fixtures,
) -> None:
    banned = FrozenOrderedDict(
        (f"packages/{layer}/src/{name}", found)
        for layer in ("core", "ui")
        for name, found in EVERYWHERE.items()
    )
    run = fixtures.check(
        "commit",
        unit="lint",
        files={path: text for path, (_, text) in banned.items()},
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    for path, (rule, _) in banned.items():
        found = FrozenList(
            line for line in lint.findings.splitlines() if f"{path}:" in line
        )
        assert len(found) == 1, (path, found)
        (finding,) = found
        assert rule in finding, (rule, finding)


TITLED = """export const titled = (): string =>
	`${document.title} ${window.name} ${localStorage.length}`;
"""


def test_a_core_or_shell_file_is_not_held_to_the_ui_bans(
    fixtures: Fixtures,
) -> None:
    titled = FrozenList(
        f"packages/{layer}/src/titled.ts" for layer in ("core", "shell")
    )
    hooked = "packages/shell/src/hooked.ts"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            **dict.fromkeys(titled, TITLED),
            hooked: 'export { useEffect } from "react";\n',
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings


# An if, a run of && and a ternary: 3 decisions.
ROUTED = """export const route = (path: string, verbose: boolean): string => {
	if (path === "") {
		return "root";
	}
	return verbose && path.length > 1 ? path : "short";
};
"""
# A JSX ternary, an && render and an Option.match: 3 decisions.
BADGED = """import { Option } from "effect";
import type { ReactElement } from "react";

interface Counted {
	readonly count: number;
	readonly label: Option.Option<string>;
}

export const Badge = (props: Counted): ReactElement => (
	<p>
		{props.count > 0 ? <b>{props.count}</b> : <i>none</i>}
		{props.count > 9 && <span>many</span>}
		{Option.match(props.label, { onNone: () => "", onSome: (label) => label })}
	</p>
);
"""
THICK = FrozenOrderedDict({
    "packages/shell/src/route.ts": ROUTED,
    "packages/ui/src/badge.tsx": BADGED,
})


def shell_exceptions(*paths: str) -> str:
    return "".join(
        f'[[exception]]\npath = "{path}"\nrule = "shell"\nreason = "a fixture"\n'
        for path in paths
    )


def test_a_thick_shell_function_or_component_fails_shell_unless_excepted(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", unit="shell", files=THICK)
    shell = required(run.units, "shell")
    assert shell.outcome == "FAIL"
    assert "Found 2 issues" in shell.summary
    for path in THICK:
        assert path in shell.findings, path
    assert "`route` makes 3 decisions (limit 2)" in shell.findings
    assert "`Badge` makes 3 decisions (limit 2)" in shell.findings
    excepted = fixtures.check(
        "commit", files={**THICK, "exceptions.toml": shell_exceptions(*THICK)}
    )
    assert required(excepted.units, "exceptions").outcome == "ok"
    assert required(excepted.units, "shell").outcome == "ok"


def branching(name: str, count: int) -> str:
    """`count` functions of 2 decisions each."""
    return "".join(
        f"export const {name}{index} = (value: number): number =>\n\tvalue > {index} ? (value > {index + 1} ? 1 : 2) : 3;\n"
        for index in range(count)
    )


# 6 of 20 decisions in the shell and the UI, each function within the limit.
SHARED = FrozenOrderedDict({
    "packages/core/src/branches.ts": branching("core", 7),
    "packages/shell/src/branches.ts": branching("shell", 2),
    "packages/ui/src/branches.ts": branching("ui", 1),
})


def test_a_shell_and_ui_over_a_quarter_of_the_decisions_fail_shell_share(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", files=SHARED)
    assert required(run.units, "shell").outcome == "ok"
    share = required(run.units, "shell-share")
    assert share.outcome == "FAIL"
    assert "package.json: the shell makes 6 of 20 decisions" in share.findings
    excepted = fixtures.check(
        "commit",
        files={**SHARED, "exceptions.toml": shell_exceptions("package.json")},
    )
    assert required(excepted.units, "exceptions").outcome == "ok"
    assert required(excepted.units, "shell-share").outcome == "ok"
    assert (
        "shell makes 6 of 20 decisions"
        in required(excepted.units, "shell-share").summary
    )


RUN_AGAIN = """import { Effect } from "effect";
import { NodeRuntime } from "@effect/platform-node";

NodeRuntime.runMain(Effect.void);
"""
MOUNT_AGAIN = """import { RegistryProvider } from "@effect/atom-react";
import { Welcome } from "./welcome.tsx";
import { createRoot } from "react-dom/client";

createRoot(document.body).render(
\t<RegistryProvider>
\t\t<Welcome />
\t</RegistryProvider>,
);
"""


@pytest.mark.parametrize(
    ("path", "text", "first"),
    [
        (
            "packages/shell/again.ts",
            RUN_AGAIN,
            "packages/shell/main.ts:5: packages/shell calls NodeRuntime.runMain 2 times",
        ),
        (
            "packages/ui/src/again.tsx",
            MOUNT_AGAIN,
            "packages/ui/src/main.tsx:5: packages/ui calls createRoot 2 times",
        ),
    ],
    ids=["run-main", "create-root"],
)
def test_a_second_entry_point_fails_entry_naming_each(
    fixtures: Fixtures, path: str, text: str, first: str
) -> None:
    run = fixtures.check("commit", unit="entry", files={path: text})
    entry = required(run.units, "entry")
    assert entry.outcome == "FAIL"
    assert first in entry.findings
    assert f"{path}:" in entry.findings


@pytest.mark.parametrize(
    ("path", "diagnostic"),
    [
        (
            "packages/shell/main.ts",
            "packages/shell requires one NodeRuntime.runMain",
        ),
        ("packages/ui/src/main.tsx", "packages/ui requires one createRoot"),
    ],
)
def test_an_application_requires_an_entry_point(
    fixtures: Fixtures, path: str, diagnostic: str
) -> None:
    run = fixtures.check("commit", unit="entry", files={path: "export {};\n"})
    entry = required(run.units, "entry")
    assert entry.outcome == "FAIL"
    assert diagnostic in entry.findings


def test_two_runtime_starts_on_the_same_line_count_separately(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit",
        unit="entry",
        files={
            "packages/shell/main.ts": RUN_AGAIN.rstrip()
            + " NodeRuntime.runMain(Effect.void);\n"
        },
    )
    entry = required(run.units, "entry")
    assert entry.outcome == "FAIL"
    assert "calls NodeRuntime.runMain 2 times" in entry.findings


def test_a_shell_library_does_not_require_a_runtime(fixtures: Fixtures) -> None:
    run = fixtures.check(
        "commit",
        unit="entry",
        files={
            "packages/shell/main.ts": "export {};\n",
            "packages/shell/package.json": (
                '{"name": "@fixture/shell", "type": "module", '
                '"standards": {"layer": "shell", "library": true}}\n'
            ),
        },
    )
    assert required(run.units, "entry").outcome == "ok"


def test_a_react_root_must_render_the_registry_provider(
    fixtures: Fixtures,
) -> None:
    source = MOUNT_AGAIN.replace("<RegistryProvider>", "<>").replace(
        "</RegistryProvider>", "</>"
    )
    run = fixtures.check(
        "commit", unit="entry", files={"packages/ui/src/main.tsx": source}
    )
    entry = required(run.units, "entry")
    assert entry.outcome == "FAIL"
    assert "render RegistryProvider" in entry.findings


def test_an_empty_registry_provider_cannot_enable_document(
    fixtures: Fixtures,
) -> None:
    path = "packages/ui/src/main.tsx"
    source = """import { RegistryProvider as Provider } from "@effect/atom-react";
import { createRoot as mount } from "react-dom/client";

mount(globalThis.document.body).render(<Provider />);
"""
    run = fixtures.check("commit", unit="entry,lint", files={path: source})
    entry = required(run.units, "entry")
    assert entry.outcome == "FAIL"
    assert "render RegistryProvider" in entry.findings
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert any(
        path in line
        and "document" in line
        and "eslint(no-restricted-properties)" in line
        for line in lint.findings.splitlines()
    )


def test_only_the_mount_file_may_read_document(fixtures: Fixtures) -> None:
    run = fixtures.check(
        "commit",
        unit="entry,lint",
        files={
            "packages/ui/src/main.tsx": MOUNT_AGAIN.replace(
                "document.body",
                "Date.now() ? document.body : globalThis.document.body",
            )
            + "\nexport const size = globalThis.localStorage.length;\n",
            "packages/ui/src/other.ts": (
                "export const body = document.body ?? globalThis.document.body;\n"
            ),
        },
    )
    assert required(run.units, "entry").outcome == "ok"
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    restricted = FrozenList(
        line
        for line in lint.findings.splitlines()
        if "eslint(no-restricted-" in line
    )
    assert len(restricted) == 4
    assert any(
        "packages/ui/src/main.tsx" in line and "Date" in line
        for line in restricted
    )
    assert any(
        "packages/ui/src/main.tsx" in line and "localStorage" in line
        for line in restricted
    )
    assert (
        sum(
            "packages/ui/src/other.ts" in line and "document" in line
            for line in restricted
        )
        == 2
    )


def test_a_root_can_render_the_registry_provider_with_create_element(
    fixtures: Fixtures,
) -> None:
    path = "packages/ui/src/main.tsx"
    source = """import { RegistryProvider as Provider } from "@effect/atom-react";
import { Welcome } from "./welcome.tsx";
import { createElement as element } from "react";
import { createRoot as mount } from "react-dom/client";

mount(globalThis.document.body).render(element(Provider, {}, element(Welcome)));
"""
    run = fixtures.check("commit", unit="entry,lint", files={path: source})
    assert required(run.units, "entry").outcome == "ok"
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings


# Each kind of export the core's API may not have, the class's through an alias.
UNDATA = FrozenOrderedDict({
    "packages/core/src/payload.ts": (
        "export interface Payload {\n"
        "\treadonly bytes: Uint8Array;\n"
        "\treadonly cause: Error;\n"
        "}\n"
    ),
    "packages/core/src/callback.ts": (
        "export const applied = (f: (n: number) => number): number => f(1);\n"
    ),
    "packages/core/src/promised.ts": (
        "export const promised = (): Promise<number> => Promise.resolve(1);\n"
    ),
    "packages/core/src/effect.ts": (
        'import { Effect } from "effect";\n\n'
        "export const one = (): Effect.Effect<number> => Effect.succeed(1);\n"
    ),
    "packages/core/src/iterated.ts": (
        "export const counted = (values: Iterable<number>): number =>\n"
        "\t[...values].length;\n"
    ),
    "packages/core/src/runner.ts": (
        "class Runner {\n"
        "\trun(): number {\n"
        "\t\treturn 1;\n"
        "\t}\n"
        "}\n\n"
        "type Ran = Runner;\n\n"
        "export const runner = (ran: Ran): Ran => ran;\n"
    ),
})


def api_exceptions(*paths: str) -> str:
    return "".join(
        f'[[exception]]\npath = "{path}"\nrule = "api"\nreason = "a fixture"\n'
        for path in paths
    )


def test_a_core_export_that_takes_more_than_data_fails_api_unless_excepted(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", unit="api", files=UNDATA)
    api = required(run.units, "api")
    assert api.outcome == "FAIL"
    assert "Found 7 issues" in api.summary
    for path in UNDATA:
        assert path in api.findings, path
    assert "`promised` reaches `Promise`" in api.findings
    assert "`one` reaches `Effect.Effect`" in api.findings
    assert "`Payload` reaches `Uint8Array`" in api.findings
    assert "`Payload` reaches `Error`" in api.findings
    excepted = fixtures.check(
        "commit", files={**UNDATA, "exceptions.toml": api_exceptions(*UNDATA)}
    )
    assert required(excepted.units, "exceptions").outcome == "ok"
    assert required(excepted.units, "api").outcome == "ok"


@pytest.mark.parametrize("extends_ignored_config", [True, False])
def test_measurement_verification_rejects_unkeyed_config_changes(
    tmp_path: Path, *, extends_ignored_config: bool
) -> None:
    test = "packages/core/src/witness.test.ts"
    options_file = "local-options.json"
    nested_config = "packages/core/tsconfig.json"
    config: dict[str, JsonValue] = {
        "compilerOptions": {
            "types": [],
            "module": "esnext",
            "noResolve": True,
            "libReplacement": False,
        },
        "files": ["packages/core/src/app.ts"],
    }
    project = tmp_path / "project"
    project.mkdir()
    _ = git(project, "init", "-q")
    (project / "packages/core/src").mkdir(parents=True)
    files = {
        ".gitignore": f"/{options_file}\n/{nested_config}\n",
        "tsconfig.json": (
            f'{{"extends":"./{options_file}"}}'
            if extends_ignored_config
            else json.dumps(config)
        ),
        "packages/core/src/app.ts": "export const data = 1;\n",
        test: "export const witness = 1;\n",
    }
    for path, contents in files.items():
        _ = (project / path).write_text(contents, newline="\n")
    if extends_ignored_config:
        _ = (project / options_file).write_text(
            json.dumps(config), newline="\n"
        )
    gate = Fixtures(tmp_path, project)
    flags = ("--checks=api",)
    initial = gate.run("commit", project, *flags)
    assert initial.status == 0, initial.failing()

    _ = (project / test).write_text("export const witness = 2;\n", newline="\n")
    if extends_ignored_config:
        _ = (project / options_file).write_text(
            json.dumps({**config, "files": ["packages/core/src/app.ts", test]}),
            newline="\n",
        )
    else:
        eligible = gate.run("step", project, *flags, "--verify")
        assert eligible.status == 0, eligible.failing()
        _ = (project / nested_config).write_text(
            '{"include":["src"]}', newline="\n"
        )
    verified = gate.run("step", project, *flags, "--verify")
    api = required(verified.units, "api")
    assert api.outcome == "FAIL"
    assert "no recorded pass" in api.summary


def test_measurement_does_not_record_a_changed_source_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    _ = git(project, "init", "-q")
    _ = (project / "tsconfig.json").write_text(
        json.dumps({
            "compilerOptions": {
                "types": [],
                "module": "esnext",
                "noResolve": True,
                "libReplacement": False,
            },
            "files": ["src/app.ts"],
        }),
        newline="\n",
    )
    _ = (project / "src/app.ts").write_text(
        "export const data = 1;\n", newline="\n"
    )
    _ = (project / "witness.test.ts").write_text(
        "export const witness = 1;\n", newline="\n"
    )
    gate = Fixtures(tmp_path, project)
    compiler = shutil.which("typescript-measure")
    assert compiler is not None
    added = "src/late.ts"
    wrapper = tmp_path / "typescript-measure"
    _ = wrapper.write_text(
        "\n".join((
            "#!/usr/bin/env bash",
            'if [ "$1" != --version ]; then',
            f'    printf "%s" "$FIXTURE_LATE_SOURCE" >{added}',
            "fi",
            'exec "$FIXTURE_MEASURE" "$@"',
            "",
        )),
        newline="\n",
    )
    wrapper.chmod(0o755)
    flags = (f"--checks={','.join(MEASURES)}",)
    with monkeypatch.context() as context:
        context.setenv("PATH", str(tmp_path), prepend=os.pathsep)
        context.setenv("FIXTURE_MEASURE", compiler)
        context.setenv(
            "FIXTURE_LATE_SOURCE",
            required(UNDATA, "packages/core/src/callback.ts"),
        )
        # The tree changes during this run, so the Python gate, run after
        # it, would measure another tree: it is held to the guard below.
        _ = gate.done("commit", project, *flags)
    assert (project / added).is_file()
    verified = gate.run("step", project, *flags, "--verify")
    for unit in MEASURES:
        verdict = required(verified.units, unit)
        assert verdict.outcome == "FAIL", (unit, verdict)
        assert "no recorded pass" in verdict.summary
    rerun = gate.run("commit", project, "--checks=api")
    assert added in required(rerun.units, "api").findings
    (project / added).unlink()
    with monkeypatch.context() as context:
        context.setenv("PATH", str(tmp_path), prepend=os.pathsep)
        context.setenv("FIXTURE_MEASURE", compiler)
        context.setenv(
            "FIXTURE_LATE_SOURCE",
            required(UNDATA, "packages/core/src/callback.ts"),
        )
        gated = gate.all_gated(project, "commit", MEASURES)
    for unit in MEASURES:
        python = required(gated, unit)
        assert python.status == "failed", (unit, python)
        assert CHANGED in python.log, (unit, python)


def repin(project: Path, package: str, version: str) -> None:
    """Sets an installed package's version, writing a new file in place of
    the one linked to the shared install."""
    path = project / "node_modules" / package / "package.json"
    text = path.read_text()
    path.unlink()
    _ = path.write_text(
        re.sub(r'"version": "[^"]+"', f'"version": "{version}"', text, count=1)
    )


@pytest.mark.parametrize(
    ("vitest", "held"),
    [(True, True), (False, False)],
    ids=["with-effect-vitest", "without-effect-vitest"],
)
def test_effect_is_held_to_its_pin_only_beside_effect_vitest(
    fixtures: Fixtures, *, vitest: bool, held: bool
) -> None:
    project = fixtures.project(COMPLIANT, NO_FILES)
    repin(project, "effect", "4.0.0")
    if not vitest:
        shutil.rmtree(project / "node_modules/@effect/vitest")
    done = fixtures.done("step", project, "--checks=")
    assert ("is not EFFECT=" in done.stderr) is held, done.stderr
    assert (done.returncode == 2) is held


def test_untyped_json_fails_the_typescript_and_javascript_gate(
    fixtures: Fixtures,
) -> None:
    typed = "packages/core/src/raw.ts"
    untyped = "packages/core/src/raw.cjs"
    project = fixtures.project(
        COMPLIANT,
        {
            typed: (
                "export const decode = (response: Response) => response.json();\n"
            ),
            untyped: (
                "const { parse } = globalThis.JSON;\nmodule.exports = parse;\n"
            ),
        },
    )
    _ = git(project, "rm", "tsconfig.json")
    _ = git(project, "commit", "-qm", "Run without a TypeScript config")
    lint = required(
        fixtures.run("commit", project, "--checks=lint").units, "lint"
    )
    assert lint.outcome == "FAIL"
    for path in (typed, untyped):
        assert any(
            path in line and "standards(no-untyped-json)" in line
            for line in lint.findings.splitlines()
        ), lint.findings


def test_disabling_the_untyped_json_rule_drifts(fixtures: Fixtures) -> None:
    config = EXTENDING.replace(
        "{rules}", '{ "standards/no-untyped-json": "off" }'
    )
    run = fixtures.check(
        "commit", unit="exceptions", files={"oxlint.config.ts": config}
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "drift:rules.standards/no-untyped-json" in exceptions.findings


def test_an_untracked_file_fails_before_and_after_commit_without_a_recorded_pass(
    fixtures: Fixtures,
) -> None:
    project = fixtures.project(COMPLIANT, NO_FILES)
    flags = ("--checks=format,lint,api",)
    baseline = fixtures.run("commit", project, *flags)
    assert baseline.status == 0, baseline.failing()

    broken = "packages/core/src/broken.ts"
    _ = (project / broken).write_text(
        "export let broken = (f: (n: number) => number): number =>  f(1)\n",
        newline="\n",
    )
    untracked = fixtures.run("commit", project, *flags)
    _ = git(project, "add", "-A")
    _ = git(project, "commit", "-qm", "Commit the broken file")
    committed = fixtures.run("commit", project, *flags)

    for run in (untracked, committed):
        assert run.status == 1
        for unit in ("format", "lint", "api"):
            verdict = required(run.units, unit)
            assert verdict.outcome == "FAIL"
            assert broken in verdict.findings


CLOSED_PROGRAM = """\
{
  "compilerOptions": {
    "types": [],
    "noResolve": true,
    "module": "esnext",
    "libReplacement": false
  },
  "files": ["src/app.mts"]
}
"""
OPEN_PROGRAM = '{"compilerOptions":{"types":[]},"include":["src"]}\n'


@pytest.mark.parametrize(
    ("test", "source", "config", "passes"),
    [
        (
            "tests/private.test.ts",
            "export const ready = true;\n",
            CLOSED_PROGRAM,
            True,
        ),
        (
            "src/private.spec.ts",
            "export {};\n",
            CLOSED_PROGRAM.replace(
                '["src/app.mts"]', '["src/app.mts", "src/private.spec.ts"]'
            ),
            False,
        ),
        (
            "tests/private.spec.ts",
            'import "../tests/private.spec.js";\n',
            OPEN_PROGRAM,
            False,
        ),
    ],
)
def test_measurement_reuses_a_pass_only_when_the_program_excludes_the_test(
    tmp_path: Path, test: str, source: str, config: str, *, passes: bool
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _ = git(project, "init", "-q")
    cache = project / "node_modules" / ".cache" / "standards"
    cache.mkdir(parents=True)
    if passes:
        install_witness_fixture(project)
    write_project_file(project / ".gitignore", "node_modules/\n")
    write_project_file(project / "tsconfig.json", config)
    write_project_file(project / "src/app.mts", source)
    test_before = (
        "export const fixturePrivate = true;\n"
        if passes
        else "declare const fixturePrivate: string;\n"
    )
    write_project_file(project / test, test_before)
    gate = Fixtures(tmp_path, project)
    flags = () if passes else ("--checks=shell",)
    first = gate.done("commit", project, *flags)
    assert first.returncode == 0, first.stdout + first.stderr
    write_project_file(project / test, "export const fixturePrivate = false;\n")
    result = gate.done("commit", project, "--verify", "--checks=shell")
    assert (result.returncode == 0) == passes, result.stdout + result.stderr


def write_project_file(path: Path, text: str) -> None:
    path.parent.mkdir(exist_ok=True, parents=True)
    _ = path.write_text(text, encoding="utf-8")


def install_witness_fixture(project: Path) -> None:
    dependency = project.parent / "dependency"
    write_project_file(
        dependency / "package.json",
        '{"name":"@types/proof-fixture","version":"1.0.0","types":"index.d.ts"}',
    )
    write_project_file(
        dependency / "index.d.ts", "declare const ambient: string;\n"
    )
    _ = subprocess.run(
        (
            "npm",
            "install",
            "--no-audit",
            "--no-fund",
            "--ignore-scripts",
            "--no-save",
            "--no-package-lock",
            "--install-links",
            str(dependency),
        ),
        cwd=project,
        check=True,
    )


def test_lint_reports_a_purity_exception_after_its_import_is_removed(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/purity.ts"
    rule = "purity:react"
    exception = entry(path, rule)
    live = fixtures.check(
        "commit",
        unit="lint",
        files={path: REACTED, "exceptions.toml": exception},
    )
    assert required(live.units, "lint").outcome == "ok"
    clean = 'export const version = "42";\n'
    stale = fixtures.check(
        "commit", unit="lint", files={path: clean, "exceptions.toml": exception}
    )
    lint = required(stale.units, "lint")
    assert lint.outcome == "FAIL"
    assert f"exceptions.toml ({path}, {rule})" in lint.findings
    fixed = fixtures.check("commit", unit="lint", files={path: clean})
    assert required(fixed.units, "lint").outcome == "ok"


def test_knip_reports_an_unused_exception_after_its_finding_is_removed(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/index.ts"
    rule = "unused"
    run = fixtures.check(
        "step",
        unit="unused-tests",
        files={"exceptions.toml": entry(path, rule)},
    )
    unused = required(run.units, "unused-tests")
    assert unused.outcome == "FAIL"
    assert f"exceptions.toml ({path}, {rule})" in unused.findings


def test_mutation_reports_an_exception_when_every_mutant_is_killed(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/chosen.mjs"
    test = "packages/core/src/chosen.test.mjs"
    files = {
        path: "export const chosen = (value) => value + 1;\n",
        "exceptions.toml": entry(path, "mutation"),
        "stryker.conf.json": json.dumps({
            "mutate": [path],
            "testRunner": "command",
            "commandRunner": {"command": f"node --test {test}"},
            "tsconfigFile": "",
            "coverageAnalysis": "off",
            "thresholds": {"break": 100},
        }),
    }
    imported = 'import { chosen } from "./chosen.mjs";\n'
    live = fixtures.check(
        "release",
        unit="mutation",
        files={**files, test: imported + "chosen(3);\n"},
    )
    mutation = required(live.units, "mutation")
    assert mutation.outcome == "ok", mutation.findings
    stale = fixtures.check(
        "release",
        unit="mutation",
        files={
            **files,
            test: imported
            + 'import assert from "node:assert/strict";\nassert.equal(chosen(3), 4);\n',
        },
    )
    mutation = required(stale.units, "mutation")
    assert mutation.outcome == "FAIL", mutation.findings
    assert f"exceptions.toml ({path}, mutation)" in mutation.findings


def test_oxlint_uses_the_projects_imports_plugins_and_paths(
    fixtures: Fixtures,
) -> None:
    paths = ("selected.ts", "ordinary.ts", "ignored.ts")
    root = "packages/core/src"
    project = fixtures.project(
        COMPLIANT,
        {
            "oxlint.config.ts": """import { config } from "./lint-settings.mjs";
export default config;
""",
            "lint-settings.mjs": """import policy from "#standards/oxlint";
export const config = {
  extends: [policy],
  jsPlugins: ["./local-lint.mjs"],
  overrides: [{
    files: ["packages/core/src/selected.ts", "packages/core/src/ignored.ts"],
    rules: { "local/report": "error" },
  }],
  ignorePatterns: ["packages/core/src/ignored.ts"],
};
""",
            "local-lint.mjs": """export default {
  meta: { name: "local" },
  rules: {
    report: {
      create: (context) => ({
        Program: (node) => context.report({ node, message: "Local lint rule ran." }),
      }),
    },
  },
};
""",
            **{
                f"{root}/{path}": "export const visible = true;\n"
                for path in paths
            },
        },
    )
    run = fixtures.run("commit", project, "--checks=lint,exceptions")
    lint = required(run.units, "lint")
    drift = required(run.units, "exceptions")
    assert lint.outcome == "FAIL"
    reported = FrozenList(
        line
        for line in lint.findings.splitlines()
        if "Local lint rule ran." in line
    )
    assert len(reported) == 1, lint.findings
    (finding,) = reported
    assert finding.startswith(f"{root}/selected.ts:"), finding
    assert drift.outcome == "FAIL"
    assert "drift:ignorePatterns:packages/core/src/ignored.ts" in drift.findings
    assert "drift:extends" not in drift.findings
    assert not git(project, "status", "--short", "--untracked-files=no")


def test_oxlint_reports_an_unused_native_disable_as_an_error(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            "oxlint.config.ts": (
                'import shared from "#standards/oxlint";\n'
                'export default { extends: [shared], options: { reportUnusedDisableDirectives: "off" } };\n'
            ),
            "packages/core/src/stale.ts": (
                "// oxlint-disable-next-line no-bitwise\n"
                "export const visible = true;\n"
            ),
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert any(
        "Unused oxlint-disable directive" in line and "[Error]" in line
        for line in lint.findings.splitlines()
    ), lint.findings


def test_oxlint_drift_names_a_rule_with_unknown_severity(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit",
        unit="exceptions",
        files={
            "oxlint.config.ts": EXTENDING.replace(
                "{rules}", '{ "no-bitwise": "mistyped" }'
            )
        },
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "oxlint.config.ts: rules.no-bitwise has unknown Oxlint severity" in (
        exceptions.findings
    )


def test_untyped_lint_audit_uses_the_gate_config(tmp_path: Path) -> None:
    path = "src/flags.mjs"
    project = tmp_path / "project"
    project.mkdir()
    _ = git(project, "init", "-q")
    write_project_file(project / ".gitignore", "node_modules/\n")
    write_project_file(
        project / ".oxlintrc.json", '{"rules":{"no-bitwise":"unknown"}}'
    )
    write_project_file(
        project / path, "export const flags = (left, right) => left | right;\n"
    )
    write_project_file(
        project / "exceptions.toml", entry(path, "lint/eslint/no-bitwise")
    )
    fixtures = Fixtures(tmp_path, project)
    run = fixtures.run("commit", project, "--checks=lint", "--no-cache")
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings


def test_ui_layer_bans_keep_the_effective_project_override(
    fixtures: Fixtures,
) -> None:
    path = "packages/ui/src/extra.ts"
    run = fixtures.check(
        "commit",
        unit="lint",
        files={
            path: (
                "export const read = (): string => "
                "console.constructor.name + document.title + "
                "globalThis.console.constructor.name;\n"
            ),
            "oxlint.config.ts": """import shared from "#standards/oxlint";

export default {
  extends: [shared],
  overrides: [
    { files: ["packages/ui/src/extra.ts"], rules: {
      "no-restricted-globals": ["error", { message: "Old project ban.", name: "console" }],
    } },
    { files: ["packages/ui/src/extra.ts"], rules: {
      "no-restricted-globals": ["error", { message: "Current project ban.", name: "console" }],
      "no-restricted-properties": ["error", {
        message: "Project property ban.", object: "globalThis", property: "console",
      }],
    } },
  ],
};
""",
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert "Current project ban." in lint.findings
    assert "'globalThis.console' is restricted" in lint.findings
    assert "a browser global in a component" in lint.findings
    assert "Old project ban." not in lint.findings


def test_a_browser_global_finding_keeps_its_lint_exception_live(
    fixtures: Fixtures,
) -> None:
    path = "packages/ui/src/extra.ts"
    rule = "lint/eslint/no-restricted-globals"
    exception = entry(path, rule)
    live = fixtures.check(
        "commit",
        unit="lint",
        files={
            path: "export const title = (): string => document.title;\n",
            "exceptions.toml": exception,
        },
    )
    lint = required(live.units, "lint")
    assert lint.outcome == "ok", lint.findings
    stale = fixtures.check(
        "commit",
        unit="lint",
        files={
            path: 'export const title = (): string => "Fixture";\n',
            "exceptions.toml": exception,
        },
    )
    lint = required(stale.units, "lint")
    assert lint.outcome == "FAIL"
    assert (
        f"exceptions.toml ({path}, {rule}): matches no finding" in lint.findings
    )


def test_failed_oxlint_config_loading_reports_the_failure_without_stale_drift(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit",
        unit="exceptions",
        files={
            "oxlint.config.ts": """import shared from "#standards/oxlint";

export default {
  extends: [shared],
  jsPlugins: ["./missing-plugin.mjs"],
  rules: { "no-bitwise": "warn" },
};
""",
            "exceptions.toml": entry(
                "oxlint.config.ts", "drift:rules.eslint/no-bitwise"
            ),
        },
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "missing-plugin.mjs" in exceptions.findings
    assert "matches no drift" not in exceptions.findings
