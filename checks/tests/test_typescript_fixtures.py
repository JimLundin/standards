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
import tempfile
from dataclasses import dataclass
from pathlib import Path
lazy from collections.abc import Mapping

import pytest
from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.decoding import JsonValue, decode_json
from checks.core.values import required
from tests.helpers import STANDARDS
from tests.test_lib import git

TYPESCRIPT = STANDARDS / "typescript"
FIXTURES = TYPESCRIPT / "fixtures"
COMPLIANT = "compliant"
# The standard's config files that a project copies to its root. Oxlint's
# type-aware rules read the tsconfig.json there, which extends the
# standard's. Oxlint, knip and vitest run on the standard's configs, as in a
# project without its own.
COPIED = FrozenList(("stryker.config.json", "tsconfig.base.json"))
OUTCOMES = FrozenOrderedSet(("ok", "flaky", "skip", "FAIL"))
NO_FILES: FrozenOrderedDict[str, str] = FrozenOrderedDict()
LOGS = re.compile(r"^tier: \w+, logs: (.+)$")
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
    installed: Path

    def check(
        self,
        tier: str,
        tree: str = COMPLIANT,
        files: Mapping[str, str] = NO_FILES,
    ) -> Checked:
        return self.run(tier, self.project(tree, files))

    def run(self, tier: str, project: Path) -> Checked:
        done = self.done(tier, project)
        return checked(done.returncode, done.stdout)

    def done(
        self, tier: str, project: Path
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ("bash", str(TYPESCRIPT / "check.sh"), tier, str(project)),
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "STANDARDS_CACHE": str(self.root / "cache")},
        )

    def project(self, tree: str, files: Mapping[str, str]) -> Path:
        work = Path(tempfile.mkdtemp(prefix=f"{tree}.", dir=self.root))
        project = work / "project"
        lay(FIXTURES / COMPLIANT, project)
        for name in COPIED:
            lay(TYPESCRIPT / name, project / name)
        if tree != COMPLIANT:
            lay(FIXTURES / tree, project)
        for path, text in files.items():
            (project / path).parent.mkdir(parents=True, exist_ok=True)
            _ = (project / path).write_text(text, newline="\n")
        _ = shutil.copytree(
            self.installed / "node_modules",
            project / "node_modules",
            symlinks=True,
            copy_function=os.link,
        )
        _ = git(work, "init", "-q", "--bare", "origin.git")
        _ = git(project, "init", "-q")
        for setting in (
            ("user.name", "fixture"),
            ("user.email", "fixture@example.com"),
        ):
            _ = git(project, "config", *setting)
        _ = git(project, "remote", "add", "origin", str(work / "origin.git"))
        _ = git(project, "add", "-A")
        _ = git(project, "commit", "-q", "-m", "fixture")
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
    installed = root / "installed"
    lay(FIXTURES / COMPLIANT, installed)
    _ = subprocess.run(
        ("npm", "ci", "--no-audit", "--no-fund", "--loglevel=error"),
        cwd=installed,
        check=True,
    )
    return Fixtures(root, installed)


COMMIT_UNITS = FrozenList((
    "exceptions",
    "workflows",
    "format",
    "lint",
    "types",
    "unused",
))
STEP_UNITS = FrozenList((*COMMIT_UNITS, "unused-tests", "test"))


def assert_workflows_only_skipped(run: Checked) -> None:
    assert run.status == 0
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


MAIN = (FIXTURES / COMPLIANT / "packages/core/src/main.tsx").read_text()


def casing(imported: str, name: str) -> FrozenOrderedDict[str, str]:
    welcome = 'import { Welcome } from "./welcome.tsx";'
    assert welcome in MAIN
    return FrozenOrderedDict({
        "packages/core/src/casing.ts": CASING,
        "packages/core/src/casing.test.ts": CASED,
        "packages/core/src/main.tsx": MAIN.replace(
            welcome, f'import {{ {imported} }} from "./casing.ts";\n{welcome}'
        ).replace('name="Ada"', f"name={{{name}}}"),
    })


def test_an_export_only_a_test_imports_fails_unused_naming_it(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("commit", files=casing("upper", 'upper("Ada")'))
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    assert re.search(
        r"^lower +packages/core/src/casing\.ts", unused.findings, re.MULTILINE
    )


def test_an_export_an_entry_also_imports_passes_unused(
    fixtures: Fixtures,
) -> None:
    files = casing("lower, upper", 'lower(upper("Ada"))')
    run = fixtures.check("commit", files=files)
    unused = required(run.units, "unused")
    assert unused.outcome == "ok", unused.findings


HELPER = FrozenOrderedDict({
    "packages/core/test/named.ts": 'export const named = "Ada";\n'
})


def test_a_test_helper_no_test_imports_fails_unused_tests_naming_it(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check("step", files=HELPER)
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
    run = fixtures.check("commit", files=files)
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
    run = fixtures.check("step", files=piped("package.json"))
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
    run = fixtures.check("step", files=files)
    unused_tests = required(run.units, "unused-tests")
    assert unused_tests.outcome == "FAIL"
    assert (
        f"exceptions.toml ({manifest}): unused name `cargo` matches no"
        " finding; fix: remove it from `names`"
    ) in unused_tests.findings
    assert "`wasm-pack`" not in unused_tests.findings
    assert "Unlisted binaries" not in unused_tests.findings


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
    run = fixtures.check("commit", files=files)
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


@pytest.mark.parametrize(
    ("config", "named"),
    [
        ('{ "project": ["src/index.ts!"] }', "project sets `src/index.ts!`"),
        (
            '{ "entry": ["src/**/*.ts!"] }',
            "entry has the wildcard `src/**/*.ts!`",
        ),
        ('{ "ignore": ["!src/**"] }', "ignore negates `!src/**`"),
        (
            '{ "workspaces": { "packages/core": { "ignore": ["src/**"] } } }',
            "workspaces.packages/core.ignore sets `src/**`",
        ),
        (
            '{ "rules": { "exports": "off" } }',
            'rules sets `{"exports": "off"}`',
        ),
        ('{ "entry": ["src/dead.ts"] }', "entry lacks `!` on `src/dead.ts`"),
    ],
    ids=[
        "project",
        "wildcard-entry",
        "negation",
        "workspace-ignore",
        "rules",
        "entry-without-production",
    ],
)
def test_a_knip_config_that_relaxes_knip_fails_exceptions_naming_it(
    fixtures: Fixtures, config: str, named: str
) -> None:
    run = fixtures.check("commit", files={"knip.json": f"{config}\n"})
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert named in exceptions.findings


def test_a_drift_exception_no_longer_allows_a_knip_ignore(
    fixtures: Fixtures,
) -> None:
    path = "packages/core/src/casing.ts"
    files = {
        **casing("upper", 'upper("Ada")'),
        "knip.json": f'{{ "ignore": ["{path}"] }}\n',
        "exceptions.toml": (
            "[[exception]]\n"
            'path = "knip.json"\n'
            f'rule = "drift:ignore:{path}"\n'
            'reason = "a fixture"\n'
        ),
    }
    run = fixtures.check("commit", files=files)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert f"knip.json: ignore sets `{path}`" in exceptions.findings


def test_a_knip_production_entry_naming_one_file_passes_exceptions(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit", files={**CLI, "knip.json": '{ "entry": ["src/cli.ts!"] }\n'}
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "ok", exceptions.findings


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
    run = fixtures.run("commit", project)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert f"{dead}: git ignores" in exceptions.findings


def test_a_pnpm_workspace_fails_exceptions_naming_it(
    fixtures: Fixtures,
) -> None:
    run = fixtures.check(
        "commit", files={"pnpm-workspace.yaml": "packages:\n  - packages/*\n"}
    )
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "pnpm-workspace.yaml: " in exceptions.findings


def test_an_entry_naming_an_ignored_untracked_file_fails_exceptions(
    fixtures: Fixtures,
) -> None:
    hidden = (
        'import { shout } from "./extra.ts";\n\nconsole.log(shout("Ada"));\n'
    )
    run = fixtures.check(
        "commit",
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
    run = fixtures.check("commit", files=CLI)
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    assert re.search(r"^src/extra\.ts", unused.findings, re.MULTILINE)


def test_a_declared_entry_keeps_its_file_and_imports(
    fixtures: Fixtures,
) -> None:
    declared = KNIP.replace("{", '{\n  "entry": ["src/cli.ts!"],', 1)
    assert declared != KNIP
    run = fixtures.check("commit", files={**CLI, "knip.json": declared})
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "ok", exceptions.findings
    unused = required(run.units, "unused")
    assert unused.outcome == "ok", unused.findings


def exporting_every_source() -> str:
    path = FIXTURES / COMPLIANT / "packages/core/package.json"
    export = '"./welcome": "./src/welcome.tsx"'
    text = path.read_text()
    assert export in text
    return text.replace(export, f'{export},\n    "./*": "./src/*.ts"')


def test_an_exports_pattern_leaves_an_unimported_file_s_exports_in_unused(
    fixtures: Fixtures,
) -> None:
    files = {
        "packages/core/package.json": exporting_every_source(),
        "packages/core/src/casing.ts": CASING,
        "packages/core/src/casing.test.ts": CASED,
    }
    run = fixtures.check("commit", files=files)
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
        **casing("upper", 'upper("Ada")'),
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
    run = fixtures.check("commit", files=files)
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert (
        "packages/core/src/casing.ts:3: knip tag `@public`"
        in exceptions.findings
    )


def depending_on_vue() -> str:
    path = FIXTURES / COMPLIANT / "packages/core/package.json"
    used = '"react": "19.3.1"'
    text = path.read_text()
    assert used in text
    return text.replace(used, f'{used},\n    "vue": "3.5.13"')


def test_an_unimported_vue_file_fails_unused(fixtures: Fixtures) -> None:
    files = {
        "packages/core/package.json": depending_on_vue(),
        "packages/core/src/Dead.vue": "<template><p>dead</p></template>\n",
    }
    run = fixtures.check("commit", files=files)
    unused = required(run.units, "unused")
    assert unused.outcome == "FAIL"
    assert "packages/core/src/Dead.vue" in unused.findings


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
    path = FIXTURES / COMPLIANT / "packages/core/package.json"
    used = '"@types/react": "19.3.0"'
    text = path.read_text()
    assert used in text
    return text.replace(used, f'{used},\n    "left-pad": "1.3.0"')


def test_an_unused_dev_dependency_fails_only_unused_tests(
    fixtures: Fixtures,
) -> None:
    files = {"packages/core/package.json": with_unused_dev_dependency()}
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
    run = fixtures.check("commit", files={path: text})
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
        files={suppressed: f"{comment}\nexport const suppressed = 1;\n"},
    )
    assert required(run.units, "exceptions").outcome == "FAIL"
    assert suppressed in required(run.units, "exceptions").findings


DEFERRED = """export const defer = (task: () => void): void => {
	queueMicrotask(task);
};
"""
STARTED = """const work = async (): Promise<void> => {
	await Promise.resolve();
};

export const start = (): void => {
	work();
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
        "commit", files={path: text for path, _, text in breaks}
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
        "commit", files={path: text for path, _, text in breaks}
    )
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    for path, rule, _ in breaks:
        assert findings.count(rule) == 1, rule
        assert path in findings, path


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
    run = fixtures.check("commit", files=dict.fromkeys(paths, ENTRY_CALL))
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
        "commit", files={path: text for path, _, text in breaks}
    )
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    for path, rule, _ in breaks:
        assert findings.count(rule) == 1, rule
        assert path in findings, path


# Typescript/require-await accepts an async function that returns a promise
# without awaiting it. Eslint's require-await, which doesn't, is off.
RETURNED = """export const returned = async (
	load: () => Promise<number>,
): Promise<number> => load();
"""


def test_an_async_function_returning_a_promise_unawaited_passes_lint(
    fixtures: Fixtures,
) -> None:
    returned = "packages/core/src/returned.ts"
    run = fixtures.check("commit", files={returned: RETURNED})
    lint = required(run.units, "lint")
    assert lint.outcome == "ok", lint.findings
    assert returned not in lint.findings


# A scoped plugin's rule, such as @nkzw's, is printed as `@nkzw(rule)`.
OWNED = """class Owned {
	public readonly name = "owned";
}

export const owned = (value: unknown): boolean => value instanceof Owned;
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
    assert "1 skipped" in test.summary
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
    assert "skipped" not in test.summary
    assert "Coverage report from v8" in test.findings
    mutation = required(run.units, "mutation")
    assert mutation.outcome == "ok", mutation.findings
    assert "vitest test runner" in mutation.findings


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
        files={
            tested: TESTED.replace("{name}", name).replace("{module}", module)
        },
    )
    lint = required(run.units, "lint")
    assert lint.outcome == "FAIL"
    assert rule in lint.findings
    assert tested in lint.findings


def test_a_vitest_config_with_fewer_runs_drifts(fixtures: Fixtures) -> None:
    standard = (TYPESCRIPT / "vitest.config.ts").read_text()
    lowered = re.sub(r"(fast: \{[^}]*runs: )10", r"\g<1>5", standard)
    assert lowered != standard
    run = fixtures.check("commit", files={"vitest.config.ts": lowered})
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "drift:arbitrary.fast" in exceptions.findings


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
    ],
    ids=["rule-off", "not-extending"],
)
def test_a_weaker_oxlint_config_drifts(
    fixtures: Fixtures, config: str, rule: str
) -> None:
    run = fixtures.check("commit", files={"oxlint.config.ts": config})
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
    run = fixtures.check("commit", files=NODE_IMPORTS)
    lint = required(run.units, "lint")
    findings = lint.findings
    assert lint.outcome == "FAIL"
    assert findings.count("import(no-nodejs-modules)") == len(NODE_IMPORTS)
    for path in NODE_IMPORTS:
        assert path in findings, path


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
    done = fixtures.done("step", project)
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
    lint = required(fixtures.run("commit", project).units, "lint")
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
    run = fixtures.check("commit", files={"oxlint.config.ts": config})
    exceptions = required(run.units, "exceptions")
    assert exceptions.outcome == "FAIL"
    assert "drift:rules.standards/no-untyped-json" in exceptions.findings
