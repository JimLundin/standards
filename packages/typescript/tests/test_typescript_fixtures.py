import json
import os
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
lazy from collections.abc import Mapping

import pytest
from checks.base.values import Finding, required
from checks.gates.shared import CHANGED
from checks.runtime.git import git as run_git
from checks.runtime.process import run as started
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import STANDARDS, Gated, entry, gated
lazy from checks.plan.results import UnitResult

TYPESCRIPT = STANDARDS / "packages/typescript/config"
FIXTURES = TYPESCRIPT / "fixtures"
COMPLIANT = "compliant"
COPIED = FrozenList(("stryker.config.json", "tsconfig.base.json"))
OUTCOMES = FrozenOrderedDict({
    "passed": "ok",
    "recorded": "ok",
    "flaky": "flaky",
    "skipped": "skip",
    "failed": "FAIL",
    "unproven": "FAIL",
})
NO_FILES: FrozenOrderedDict[str, str] = FrozenOrderedDict()
MEASURES = FrozenList(("api", "shell", "shell-share", "entry"))
ANSI = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: str
    summary: str
    findings: str
    count: int = 0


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
        return checked(self.gate(tier, project, *flags))

    def gate(self, tier: str, project: Path, *flags: str) -> Gated:
        return gated(
            "typescript",
            project,
            tier,
            *flags,
            environment={"STANDARDS_CACHE": str(self.root / "cache")},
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


def finding_line(finding: Finding) -> str:
    place = (
        f"{finding.path}:{finding.line}: "
        if finding.line
        else f"{finding.path}: "
        if finding.path
        else ""
    )
    return f"{place}{finding.message} [{finding.rule}]"


def verdict_of(result: UnitResult) -> Verdict:
    log = (
        Path(result.log).read_text(encoding="utf-8", errors="replace")
        if result.log
        else ""
    )
    plain = ANSI.sub("", log)
    *_, last = ("", *plain.splitlines())
    summary = (
        "passed (recorded)"
        if result.status == "recorded"
        else "no recorded pass"
        if result.status == "unproven"
        else result.reason or last
    )
    lines = "".join(
        f"{finding_line(found)}\n"
        for found in result.findings
        if found.message not in plain
    )
    return Verdict(
        required(OUTCOMES, result.status),
        summary,
        plain + lines,
        len(result.findings),
    )


def tally(verdict: Verdict) -> str:
    (line,) = (
        line
        for line in verdict.findings.splitlines()
        if line.strip().startswith("Tests ")
    )
    return line


def checked(run: Gated) -> Checked:
    verdicts = FrozenList(
        (result.unit, verdict_of(result)) for result in run.units
    )
    return Checked(
        run.status,
        FrozenOrderedDict(
            (
                unit,
                next(
                    (
                        failed
                        for name, failed in verdicts
                        if name == unit and failed.outcome == "FAIL"
                    ),
                    verdict,
                ),
            )
            for unit, verdict in verdicts
        ),
    )


def git(directory: Path, *arguments: str) -> str:
    done = run_git(str(directory), *arguments)
    assert done.returncode == 0, done.stderr
    return done.stdout


def npm(project: Path, *arguments: str) -> None:
    done = started("npm", *arguments, cwd=str(project))
    assert done.returncode == 0, done.stderr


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
    npm(project, "ci", "--no-audit", "--no-fund", "--loglevel=error")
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


RUNS = """import { Arbitrary, Effect, Schema } from "effect";
import { expect, it } from "@effect/vitest";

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


MUTATED_RUNS = """import { Arbitrary, Effect, Schema } from "effect";
import { expect, it } from "@effect/vitest";
import { greet } from "./index.ts";

const runs = Effect.map(
  Arbitrary.checkEffect(Arbitrary.schema(Schema.String), (name) => greet({ name }).endsWith(name)),
  (result) => (result._tag === "Passed" ? result.runs : 0),
);

it.effect("checks the cases of a mode of the standard", () =>
  Effect.map(runs, (count) => {
    expect([10, 1000]).toContain(count);
  }),
);
"""
FAST_RUNS = FrozenOrderedDict({
    "packages/core/src/runs.test.ts": RUNS.replace("{fast}", "10").replace(
        "{slow}", "1000"
    )
})


COMMIT_UNITS = FrozenList((
    "exceptions",
    "rules",
    "workflows",
    "doc-links",
    "glossary",
    "markdown",
    "mode",
    "parts",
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
    *COMMIT_UNITS[:12],
    "unused-tests",
    *COMMIT_UNITS[12:],
    "test",
))


def assert_workflows_only_skipped(run: Checked) -> None:
    assert run.status == 0, run.failing()
    assert run.failing() == {
        "workflows": Verdict("skip", "no workflows in .github/workflows", "")
    }


def test_the_compliant_tree_passes_commit_with_workflows_skipped(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit")
    assert_workflows_only_skipped(run)
    assert FrozenList(run.units) == COMMIT_UNITS


def assert_fast(test: Verdict) -> None:
    assert "checks 10 cases" in test.findings
    assert "1 skipped" in tally(test)
    assert "Coverage report" not in test.findings


def test_concurrent_tool_installs_are_reused_without_npm_or_npx(
    fixtures: Fixtures, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = Fixtures(tmp_path, fixtures.template)
    first = shared.project(COMPLIANT, FAST_RUNS)
    second = shared.project(COMPLIANT, FAST_RUNS)
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = (
            pool.submit(shared.run, "step", first, "--no-cache"),
            pool.submit(shared.run, "step", second, "--no-cache"),
        )
        for run in runs:
            cold = run.result()
            assert_workflows_only_skipped(cold)
            assert FrozenList(cold.units) == STEP_UNITS
            assert_fast(required(cold.units, "test"))

    lock = TYPESCRIPT / "tools" / "package-lock.json"
    digest = sha256(lock.read_bytes()).hexdigest()[:16]
    (install,) = (tmp_path / "cache" / "typescript-tools").iterdir()
    assert install.name == digest
    assert FrozenOrderedSet(
        path.name for path in install.iterdir()
    ) == FrozenOrderedSet(("node_modules", "package-lock.json", "package.json"))

    for command in ("npm", "npx"):
        blocked = tmp_path / command
        _ = blocked.write_text("#!/bin/sh\nexit 99\n", newline="\n")
        blocked.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)

    selection = "--checks=format,types,unused,unused-tests"
    warm = shared.run("step", first, selection, "--no-cache")
    assert warm.status == 0, warm.failing()
    assert FrozenList(warm.units) == (
        "format",
        "types",
        "unused",
        "unused-tests",
    )


def test_the_compliant_tree_passes_release_with_full_tests_and_mutation(
    fixtures: Fixtures,
) -> None:
    project = fixtures.project(
        COMPLIANT,
        {
            "packages/core/src/runs.test.ts": RUNS.replace(
                "{fast}", "1000"
            ).replace("{slow}", "1000"),
            "packages/core/src/modes.test.ts": MUTATED_RUNS,
        },
    )
    _ = git(project, "rm", "-q", "stryker.config.json")
    _ = git(project, "commit", "-q", "-m", "Mutate with the fallback config")
    run = fixtures.run("release", project, "--checks=test-release,mutation")
    assert run.status == 0, run.failing()
    assert FrozenList(run.units) == ("test-release", "mutation")
    test = required(run.units, "test-release")
    assert "checks 1000 cases when slow" in test.findings
    assert "skipped" not in tally(test)
    assert "Coverage report from v8" in test.findings
    mutation = required(run.units, "mutation")
    assert "vitest test runner" in mutation.findings
    assert "counted mutants killed) passes" in mutation.findings


BROKEN = FrozenOrderedDict({
    "format": "packages/core/src/tabbed.ts",
    "lint": "packages/core/src/masked.ts",
    "types": "packages/core/src/mistyped.ts",
    "unused": "packages/core/src/casing.ts",
    "api": "packages/core/src/promised.ts",
    "shell": "packages/shell/src/route.ts",
    "entry": "packages/shell/again.ts",
    "exceptions": "packages/core/src/suppressed.ts",
})
BREAKS = FrozenOrderedDict({
    "packages/core/src/tabbed.ts": (
        "export const double = (value: number): number => {\n"
        "\treturn value * 2;\n"
        "};\n"
    ),
    "packages/core/src/masked.ts": (
        "export const masked = (left: number, right: number): number =>"
        " left & right;\n"
    ),
    "packages/core/src/mistyped.ts": 'export const count: number = "one";\n',
    "packages/core/src/casing.ts": (
        "export const lower = (text: string): string => text.toLowerCase();\n"
    ),
    "packages/core/src/promised.ts": (
        "export const promised = (): Promise<number> => Promise.resolve(1);\n"
    ),
    "packages/shell/src/route.ts": (
        "export const route = (path: string, verbose: boolean): string => {\n"
        '\tif (path === "") {\n'
        '\t\treturn "root";\n'
        "\t}\n"
        '\treturn verbose && path.length > 1 ? path : "short";\n'
        "};\n"
    ),
    "packages/shell/again.ts": (
        'import { Effect } from "effect";\n'
        'import { NodeRuntime } from "@effect/platform-node";\n'
        "\n"
        "NodeRuntime.runMain(Effect.void);\n"
    ),
    "packages/core/src/suppressed.ts": (
        "/* eslint-disable */\nexport const suppressed = 1;\n"
    ),
})


def test_a_tree_breaking_each_commit_unit_fails_each_naming_its_file(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", files=BREAKS)
    assert run.status == 1
    for unit, path in BROKEN.items():
        verdict = required(run.units, unit)
        assert verdict.outcome == "FAIL", (unit, verdict)
        assert path in verdict.findings, (unit, verdict)


FAILING_TEST = """import { describe, expect, it } from "@effect/vitest";
import { greet } from "./index.ts";

describe(greet, () => {
  it("greets Ada", () => {
    expect.hasAssertions();
    expect(greet({ name: "Ada" })).toBe("Hi, Ada");
  });
});
"""
HELPER = "packages/core/test/named.ts"


def test_a_tree_failing_a_test_and_unused_tests_fails_step(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "step",
        files={
            **OWN_VITEST,
            **FAST_RUNS,
            "packages/core/src/failing.test.ts": FAILING_TEST,
            HELPER: 'export const named = "Ada";\n',
        },
        unit="unused-tests,test",
    )
    assert run.status == 1
    unused_tests = required(run.units, "unused-tests")
    assert unused_tests.outcome == "FAIL"
    assert HELPER in unused_tests.findings
    test = required(run.units, "test")
    assert test.outcome == "FAIL"
    assert "packages/core/src/failing.test.ts" in test.findings
    assert_fast(test)


def test_an_uncovered_file_and_a_stale_exception_fail_release_mutation(
    fixtures: Fixtures,
) -> None:
    uncovered = "packages/core/src/uncovered.ts"
    unmutated = "packages/core/src/named.ts"
    project = fixtures.project(
        COMPLIANT,
        {
            uncovered: (
                "export const empty = (text: string) => text.length === 0;\n"
            ),
            unmutated: "export type Name = string;\n",
            "exceptions.toml": entry(unmutated, "mutation"),
        },
    )
    _ = git(project, "rm", "-q", "stryker.config.json")
    _ = git(project, "commit", "-q", "-m", "Mutate with the fallback config")
    run = fixtures.run("release", project, "--checks=mutation")
    assert run.status == 1
    mutation = required(run.units, "mutation")
    assert mutation.outcome == "FAIL", mutation.findings
    assert f"{uncovered}: kill score 0% (0 of" in mutation.findings
    assert (
        f"exceptions.toml ({unmutated}, mutation): matches no finding"
        in mutation.findings
    )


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


CALLBACK = (
    "export const applied = (f: (n: number) => number): number => f(1);\n"
)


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
            "#!/bin/sh",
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
        context.setenv("FIXTURE_LATE_SOURCE", CALLBACK)
        _ = gate.gate("commit", project, *flags)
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
        context.setenv("FIXTURE_LATE_SOURCE", CALLBACK)
        changed = gate.run("commit", project, *flags)
    for unit in MEASURES:
        verdict = required(changed.units, unit)
        assert verdict.outcome == "FAIL", (unit, verdict)
        assert CHANGED in verdict.findings, (unit, verdict)
