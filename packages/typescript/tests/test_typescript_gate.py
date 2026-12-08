import json
import re
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import JsonValue
from checks.base.values import Finding, Verdict, required
from checks.cli import languages, package_of
from checks.gates.shared import MEASURED
from checks.plan.declaration import Command, Context
from checks.plan.units import pins_of
from checks.rules.repository import shell
from checks.runtime.git import worktree
from checks.runtime.process import script
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_names_the_fix
from standards_testkit.helpers import STANDARDS, decode_json, entry
from standards_testkit.worktrees import repository, write
lazy from checks.base.sides import Language
lazy from checks.gates.shared import Standard
lazy from checks.plan.declaration import Unit
lazy from checks.runtime.schemas import Kinds

from standards_typescript.gates.typescript import (
    LANGUAGE,
    NO_MANIFEST,
    NO_NODE,
    NO_STRYKER,
    NO_VITEST,
    TSGOLINT,
    format_inputs,
    generated_key,
    project_paths,
    tools_folder,
    units_of,
)
from standards_typescript.rules.typescript_mutation import Incremental

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))
NODE = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
case "$*" in
*knip.js*)
	for argument; do
		case $previous in
		--output-file)
			case $argument in
			json=*) report=${argument#json=} ;;
			*knip-hints.mjs=*) hints=${argument#*knip-hints.mjs=} ;;
			esac ;;
		--config) config=${argument##*/} ;;
		esac
		previous=$argument
	done
	[ -z "${KNIP_NO_REPORT:-}" ] || exit "${KNIP_STATUS:-0}"
	case $config in
	knip.json) printf '%s' "$KNIP" >"$report" ;;
	knip-tests.json) printf '%s' "$KNIP_TESTS" >"$report" ;;
	*) printf '%s' "$KNIP_AUDIT" >"$report" ;;
	esac
	printf '%s' "${KNIP_HINTS:-[]}" >"$hints"
	printf '%s' "$KNIP_TEXT"
	exit "${KNIP_STATUS:-0}" ;;
*--version*) echo v0.0.0 ;;
*require.resolve*) echo /tools/tsgolint ;;
*--debug=files*) printf '%s' "$FILES" ;;
*--rules*) printf '[]' ;;
*oxlint.imports.mjs*--format=json*)
	printf '%s' "$OXLINT_IMPORTS"
	exit "${OXLINT_IMPORTS_STATUS:-0}" ;;
*oxlint.audit.mjs*--format=json\\ --no-error-on-unmatched-pattern*)
	printf '%s' "$OXLINT_AUDIT"
	exit "${OXLINT_AUDIT_STATUS:-0}" ;;
*oxlint.config.mjs*--format=json*)
	printf '%s\\n' "${OXLINT_TSGOLINT_PATH:-} ${STANDARDS_TSGOLINT:-}" >>"$CALLS.env"
	printf '%s' "$OXLINT"
	exit "${OXLINT_STATUS:-0}" ;;
*--format=json*) printf '{"diagnostics": []}' ;;
*oxfmt*) printf '%s' "$OXFMT"; exit "${OXFMT_STATUS:-0}" ;;
*effect-tsgo*) printf '%s' "$TSGO"; exit "${TSGO_STATUS:-0}" ;;
*--print-config*) printf '%s' "$PRINTED"; exit "${PRINT_STATUS:-0}" ;;
esac
"""
ORDER = (
    "exceptions",
    "workflows",
    "doc-links",
    "glossary",
    "mode",
    "parts",
    "format",
    "lint",
    "slop",
    "types",
    "unused",
    "unused-tests",
    "api",
    "shell",
    "shell-share",
    "entry",
    "unused-members",
    "test",
    "test-release",
    "mutation",
    "duplication",
    "volume",
)
WORKSPACE = FrozenOrderedDict({
    "package.json": json.dumps({"name": "root", "workspaces": ["packages/*"]}),
    "packages/a/package.json": json.dumps({"name": "a"}),
    "packages/a/src/x.ts": "export const x = 1;\n",
    "src/y.ts": "export const y = 1;\n",
    "package-lock.json": "{}\n",
    "README.md": "# Read me\n",
})
UNFORMATTED = "packages/a/src/x.ts\n"
COMPILED = """\
src/y.ts(3,7): warning TS377136: `effect/Path#Path` is an unstable API.
src/y.ts(1,14): error TS2322: Type 'string' is not assignable to type 'number'.
error TS5083: Cannot read file 'missing.json'.
"""
CLEAN = '{"diagnostics": []}'
LINTED = json.dumps({
    "diagnostics": [
        {
            "message": "Unexpected use of '&'.",
            "code": "eslint(no-bitwise)",
            "severity": "error",
            "filename": "./src/masked.ts",
            "labels": [
                {"span": {"offset": 9, "length": 1, "line": 2, "column": 7}}
            ],
        },
        {
            "message": "Parse error",
            "severity": "warning",
            "filename": "src/broken.ts",
        },
    ]
})
NO_ISSUES = '{"issues": []}'
KNIP_REPORT = json.dumps({
    "issues": [
        {
            "file": "src/a.ts",
            "owners": [{"name": "@team"}],
            "files": [],
            "exports": [
                {"name": "lower", "line": 3, "col": 14, "pos": 60},
                {"name": "Shape", "namespace": "shapes", "line": 5},
            ],
            "duplicates": [[{"name": "a", "line": 1}, {"name": "b"}]],
        },
        {"file": "package.json", "binaries": [{"name": "wasm-pack"}]},
        {"file": "./src/dead.ts", "files": [{"name": "src/dead.ts"}]},
    ]
})
UNUSED_FINDINGS = FrozenList((
    Finding("knip/exports", "unused export `lower`", "src/a.ts", 3),
    Finding("knip/exports", "unused export `shapes.Shape`", "src/a.ts", 5),
    Finding("knip/duplicates", "duplicate export `a, b`", "src/a.ts", 1),
    Finding("knip/binaries", "unlisted binary `wasm-pack`", "package.json"),
    Finding("knip/files", "unused file `src/dead.ts`", "src/dead.ts"),
))
HINTS_REPORTER = (
    STANDARDS / "packages/typescript/config/knip-hints.mjs"
).as_posix()
HINTS = json.dumps([
    {"type": "ignoreBinaries", "identifier": "cargo", "workspace": "."},
    {"type": "ignoreDependencies", "identifier": "cargo", "workspace": "."},
])
MEASURE = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
[ -z "${DRIFT:-}" ] || printf 'changed\\n' >>"$DRIFT"
[ -z "${3:-}" ] || [ -z "${WITNESSED:-}" ] || : >"$3.outside-program"
printf '%s' "$MEASURED"
exit "${MEASURE_STATUS:-0}"
"""
SHELL_MANIFEST = json.dumps({"name": "cli", "standards": {"layer": "shell"}})
OXLINT_NAME = "oxlint.config.ts"
OXLINT_CONFIG = (
    'import standard from "#standards/oxlint";\nexport default standard;\n'
)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def tools(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = root.parent / "bin"
    write(folder, {"node": NODE})
    (folder / "node").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("CALLS", str(root.parent / "calls"))
    monkeypatch.setenv("STANDARDS_CACHE", str(root.parent / "cache"))
    for name in ("OXFMT", "TSGO", "PRINTED", "FILES", "KNIP_TEXT"):
        monkeypatch.setenv(name, "")
    for name in ("KNIP", "KNIP_TESTS", "KNIP_AUDIT"):
        monkeypatch.setenv(name, NO_ISSUES)
    monkeypatch.setenv("OXLINT", CLEAN)
    monkeypatch.setenv("OXLINT_IMPORTS", CLEAN)
    monkeypatch.setenv("OXLINT_AUDIT", CLEAN)
    tools_folder(str(STANDARDS)).mkdir(parents=True)
    return root


def context(project: Path) -> Context:
    return Context(
        str(project),
        str(STANDARDS),
        PINS,
        worktree(str(project)),
        str(project.parent / "logs"),
    )


def unit(given: Context, check: str) -> Unit:
    return next(found for found in units_of(given) if found.check == check)


def ran(given: Context, check: str, selected: FrozenList[str]) -> Verdict:
    match unit(given, check).run:
        case Command() as command:
            raise AssertionError(command)
        case Verdict() as verdict:
            return verdict
        case step:
            return step(given, selected)


def calls(project: Path) -> FrozenList[str]:
    found = project.parent / "calls"
    if not found.is_file():
        return FrozenList()
    return FrozenList(found.read_text(encoding="utf-8").splitlines())


def test_the_typescript_gate_is_declared() -> None:
    assert "typescript" in languages()
    assert package_of("typescript") is LANGUAGE
    assert LANGUAGE.language == "typescript"


def test_the_gate_declares_its_units_in_the_bash_gate_order(root: Path) -> None:
    write(
        root, {"tsconfig.json": "{}\n", "package.json": "{}\n", "src/a.ts": ""}
    )
    declared = units_of(context(root))
    assert tuple(found.check for found in declared) == ORDER
    tools = {found.check: found.tools for found in declared if found.tools}
    assert tools == {
        "workflows": ("ACTIONLINT", "SHELLCHECK"),
        "format": ("OXFMT",),
        "lint": (
            "OXLINT",
            "OXLINT_TSGOLINT",
            "CLOUDFLARE_OXLINT_CONFIG",
            "TYPESCRIPT",
            "EFFECT_TSGO",
        ),
        "slop": ("AST_GREP",),
        "types": ("TYPESCRIPT", "EFFECT_TSGO"),
        "unused": ("KNIP",),
        "unused-tests": ("KNIP",),
        "api": ("TS_MEASURE",),
        "shell": ("TS_MEASURE",),
        "shell-share": ("TS_MEASURE",),
        "entry": ("TS_MEASURE",),
        "unused-members": ("TS_MEASURE",),
        "test": ("VITEST", "EFFECT"),
        "test-release": ("VITEST", "EFFECT"),
        "mutation": ("STRYKER", "VITEST", "EFFECT"),
        "volume": ("SCC",),
    }
    tiers = {found.check: (found.tier, found.last) for found in declared}
    assert {
        check: required(tiers, check)
        for check in (
            "unused",
            "unused-tests",
            "unused-members",
            "test",
            "test-release",
        )
    } == {
        "unused": ("commit", "release"),
        "unused-members": ("release", "release"),
        "unused-tests": ("step", "release"),
        "test": ("step", "step"),
        "test-release": ("release", "release"),
    }
    (root / "tsconfig.json").unlink()
    (root / "package.json").unlink()
    names = FrozenList(found.check for found in units_of(context(root)))
    for check in ("types", "unused", "unused-tests", "test", "test-release"):
        assert check not in names
    assert "mutation" in names


def test_the_toolchain_is_the_node_pin_whatever_is_installed(
    tools: Path,
) -> None:
    pinned = f"v{required(PINS, 'NODE')}"
    assert LANGUAGE.runtime.toolchain(context(tools)) == pinned
    generated = LANGUAGE.runtime.generated(context(tools))
    assert generated is not None
    assert not generated


def test_format_is_scoped_by_the_workspaces_unless_a_config_is_kept(
    root: Path,
) -> None:
    write(root, WORKSPACE)
    scoped = LANGUAGE.runtime.packages(context(root))
    assert FrozenList(scoped) == (".", "packages/a")
    assert unit(context(root), "format").scope == "packages"
    write(root, {".oxfmtrc.json": "{}\n"})
    assert not LANGUAGE.runtime.packages(context(root))
    assert unit(context(root), "format").scope == "project"
    kept = format_inputs(context(root))
    write(root, {".oxfmtrc.json": '{"semi": false}\n'})
    changed = format_inputs(context(root))
    assert kept is not None
    assert changed is not None
    assert kept != changed


def mutation_keys(given: Context) -> Mapping[str, str] | None:
    keyed = unit(given, "mutation").package_inputs
    assert keyed is not None
    return keyed(given)


def changed(
    before: Mapping[str, str] | None, after: Mapping[str, str] | None
) -> FrozenList[str]:
    assert before is not None
    assert after is not None
    return FrozenList(
        scope for scope, key in before.items() if after.get(scope) != key
    )


def test_mutation_keys_a_package_with_the_workspace_packages_it_uses(
    root: Path,
) -> None:
    write(
        root,
        {
            **WORKSPACE,
            "packages/b/package.json": json.dumps({
                "name": "b",
                "dependencies": {"a": "*"},
            }),
            "packages/b/src/z.ts": "export const z = 1;\n",
        },
    )
    mutation = mutation_keys(context(root))
    formats = LANGUAGE.runtime.packages(context(root))
    assert FrozenList(mutation or ()) == (".", "packages/a", "packages/b")
    write(root, {"packages/a/src/x.ts": "export const x = 2;\n"})
    edited = mutation_keys(context(root))
    assert changed(mutation, edited) == ("packages/a", "packages/b")
    assert changed(formats, LANGUAGE.runtime.packages(context(root))) == (
        "packages/a",
    )
    write(root, {"packages/b/src/z.ts": "export const z = 2;\n"})
    assert changed(edited, mutation_keys(context(root))) == ("packages/b",)
    outside = replace(context(root), snapshot=None)
    assert mutation_keys(outside) == {}


def test_format_checks_the_selected_packages_with_the_standard_config(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, WORKSPACE)
    monkeypatch.setenv("OXFMT", UNFORMATTED)
    monkeypatch.setenv("OXFMT_STATUS", "1")
    verdict = ran(context(tools), "format", FrozenList(("packages/a",)))
    assert verdict.status == "failed"
    (finding,) = verdict.findings
    assert (finding.rule, finding.path) == ("oxfmt", "packages/a/src/x.ts")
    (call,) = calls(tools)
    standard = (
        STANDARDS / "packages/typescript/config/.oxfmtrc.json"
    ).as_posix()
    assert (
        f" --list-different --no-error-on-unmatched-pattern --config={standard} "
        in (f"{call} ")
    )
    checked = call.split()
    assert "packages/a/src/x.ts" in checked
    assert "README.md" in checked
    assert "package.json" in checked
    assert "src/y.ts" not in checked
    assert "package-lock.json" not in checked
    log = Path(tools.parent / "logs/format.log").read_text(encoding="utf-8")
    assert "packages/a/src/x.ts" in log


def test_format_keeps_a_project_config_and_checks_every_file(
    tools: Path,
) -> None:
    write(tools, {**WORKSPACE, ".oxfmtrc.jsonc": "{}\n"})
    assert ran(context(tools), "format", FrozenList()) == Verdict("passed")
    (call,) = calls(tools)
    assert "--config=" not in call
    assert "src/y.ts" in call.split()


def test_format_passes_without_files_and_skips_without_node(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert ran(context(tools), "format", FrozenList()) == Verdict("passed")
    assert not calls(tools)
    write(tools, {"a.ts": ""})
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert ran(context(tools), "format", FrozenList()) == NO_NODE


def test_types_reports_the_errors_effect_tsgo_found(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"tsconfig.json": "{}\n", "src/y.ts": ""})
    monkeypatch.setenv("TSGO", COMPILED)
    monkeypatch.setenv("TSGO_STATUS", "2")
    verdict = ran(context(tools), "types", FrozenList())
    assert verdict == Verdict(
        "failed",
        findings=FrozenList((
            Finding(
                "TS2322",
                "Type 'string' is not assignable to type 'number'.",
                "src/y.ts",
                1,
            ),
            Finding("TS5083", "Cannot read file 'missing.json'."),
        )),
    )
    (call,) = calls(tools)
    config = tools.parent / "logs/tsconfig.json"
    assert call.endswith(
        f" tsc@{required(PINS, 'TYPESCRIPT')} -p {config.as_posix()}"
    )
    real = tools.resolve().as_posix()
    merged = config.read_text(encoding="utf-8")
    assert decode_json(merged, dict[str, JsonValue]) == {
        "extends": [
            f"{real}/tsconfig.json",
            (
                STANDARDS / "packages/typescript/config/tsconfig.base.json"
            ).as_posix(),
        ],
        "compilerOptions": {"typeRoots": [f"{real}/node_modules/@types"]},
    }
    monkeypatch.setenv("TSGO", "")
    monkeypatch.setenv("TSGO_STATUS", "0")
    assert ran(context(tools), "types", FrozenList()) == Verdict("passed")


def test_each_unit_that_needs_node_is_skipped_with_a_fix_without_it(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "tsconfig.json": "{}\n",
            "package.json": "{}\n",
            "a.ts": "",
            "oxlint.config.ts": OXLINT_CONFIG,
        },
    )
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    checks = ("exceptions", "format", "lint", "types", "unused", "unused-tests")
    for check in checks:
        verdict = ran(context(tools), check, FrozenList())
        assert verdict == NO_NODE
    assert NO_NODE.reason
    assert_names_the_fix(f"{NO_NODE.reason}; fix: {NO_NODE.fix}")


def test_exceptions_read_the_oxlint_configs_a_project_config_resolves_to(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"oxlint.config.ts": OXLINT_CONFIG})
    monkeypatch.setenv("PRINTED", "oxlint said no\n")
    monkeypatch.setenv("PRINT_STATUS", "1")
    verdict = ran(context(tools), "exceptions", FrozenList())
    assert verdict == Verdict("failed")
    (printed,) = calls(tools)
    found = re.search(r" (\S+) (\S+) --config=\1 --print-config$", printed)
    assert found is not None
    virtual, generated = found.groups()
    assert virtual.startswith(f"{tools.resolve().as_posix()}/.standards-run.")
    inspection = tools.parent / "logs/oxlint.inspection.json.mjs"
    assert generated == inspection.as_posix()
    log = (tools.parent / "logs/exceptions.log").read_text(encoding="utf-8")
    assert "oxlint said no" in log
    folder = tools_folder(str(STANDARDS))
    assert FrozenList(folder.iterdir()) == ()
    monkeypatch.setenv("PRINTED", "{}\n")
    monkeypatch.setenv("PRINT_STATUS", "0")
    _ = ran(context(tools), "exceptions", FrozenList())
    *_, prepared, standard = calls(tools)
    assert prepared.endswith(" --print-config")
    _, run, _, *flags = standard.split(" ")
    assert flags == ["", "", "--print-config", "-c", run]
    assert run.endswith("/oxlint.config.ts")
    assert FrozenList(folder.iterdir()) == ()


def test_exceptions_validate_the_inspection_when_oxlint_cannot_load(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"oxlint.config.ts": OXLINT_CONFIG})
    write(
        tools.parent / "logs",
        {"oxlint.inspection.json": json.dumps({"extendsStandard": False})},
    )
    monkeypatch.setenv("PRINT_STATUS", "1")
    verdict = ran(context(tools), "exceptions", FrozenList())
    assert verdict.status == "failed"
    log = (tools.parent / "logs/exceptions.log").read_text(encoding="utf-8")
    assert "oxlint.config.ts doesn't extend the standard's" in log


def policy_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[Language, FrozenOrderedDict[str, str]]]:
    called: list[tuple[Language, FrozenOrderedDict[str, str]]] = []

    def recorded(
        _: Context,
        standard: Standard,
        _kinds: Kinds,
        _paths: Sequence[str],
        resolved: FrozenOrderedDict[str, str] | None = None,
    ) -> Verdict:
        called.append((
            standard.configuration.language,
            resolved or FrozenOrderedDict(),
        ))
        return Verdict("passed")

    monkeypatch.setattr(
        "standards_typescript.gates.typescript.checked_policy", recorded
    )
    return called


def test_exceptions_pass_the_resolved_configs_to_policy(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = policy_calls(monkeypatch)
    write(tools, {"oxlint.config.ts": OXLINT_CONFIG})
    monkeypatch.setenv("PRINTED", "{}\n")
    assert ran(context(tools), "exceptions", FrozenList()) == Verdict("passed")
    logs = (tools.parent / "logs").as_posix()
    ((language, resolved),) = called
    assert language == "typescript"
    assert resolved == {
        "oxlint.config.ts": f"{logs}/oxlint.project.json",
        "oxlint.config.ts#inspection": f"{logs}/oxlint.inspection.json",
        "packages/typescript/config/oxlint.config.ts": f"{logs}/oxlint.standard.json",
    }


def test_the_standards_own_exceptions_run_policy_without_oxlint(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = policy_calls(monkeypatch)
    own = Context(
        str(STANDARDS / "packages/typescript/config"),
        str(STANDARDS),
        PINS,
        worktree(str(STANDARDS / "packages/typescript/config")),
        str(tools.parent / "logs"),
    )
    assert ran(own, "exceptions", FrozenList()) == Verdict("passed")
    assert called == [("typescript", FrozenOrderedDict())]
    assert not calls(tools)


def test_the_standards_own_check_leaves_out_their_parts() -> None:
    own = context(STANDARDS / "packages/typescript/config")
    paths = project_paths(own)
    assert "tsconfig.base.json" in paths
    assert not any(
        path.startswith(("fixtures/", "measure/", "oxlint-plugins/"))
        for path in paths
    )
    assert unit(own, "format").scope == "project"


def summed(root: Path, names: FrozenList[str]) -> str:
    return sha256(
        b"".join(
            f"{sha256((root / name).read_bytes()).hexdigest()}  {name}".encode()
            + b"\0"
            for name in names
        )
    ).hexdigest()


def test_the_generated_inputs_are_fingerprinted_in_byte_order(
    root: Path,
) -> None:
    write(root, {"gen/b.ts": "b", "gen/A/z.ts": "z", "gen/a.ts": "a"})
    expected = summed(
        root, FrozenList(("./gen/A/z.ts", "./gen/a.ts", "./gen/b.ts"))
    )
    assert generated_key(str(root), "gen") == expected
    assert generated_key(str(root), "gen/") == expected


def test_generated_inputs_that_cannot_be_fingerprinted_give_no_key(
    root: Path,
) -> None:
    write(root, {"gen/a.ts": "a"})
    (root / "empty").mkdir()
    assert generated_key(str(root), "empty") is None
    assert generated_key(str(root), "missing") is None
    assert generated_key(str(root), "") is None
    (root / "linked").symlink_to(root / "gen")
    assert generated_key(str(root), "linked") is None
    (root / "gen/b.ts").symlink_to(root / "gen/a.ts")
    assert generated_key(str(root), "gen") is None


def lint_env(project: Path) -> FrozenList[str]:
    found = project.parent / "calls.env"
    return FrozenList(found.read_text(encoding="utf-8").splitlines())


def test_lint_passes_a_project_without_scripts_without_node(
    tools: Path,
) -> None:
    write(tools, {"README.md": "# Read me\n"})
    assert ran(context(tools), "lint", FrozenList()) == Verdict("passed")
    assert not calls(tools)


def test_lint_reports_the_problems_in_oxlint_json(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"src/masked.ts": "", "README.md": "# Read me\n"})
    monkeypatch.setenv("OXLINT", LINTED)
    monkeypatch.setenv("OXLINT_STATUS", "1")
    verdict = ran(context(tools), "lint", FrozenList())
    assert verdict == Verdict(
        "failed",
        findings=FrozenList((
            Finding(
                "eslint(no-bitwise)",
                "Unexpected use of '&'.",
                "src/masked.ts",
                2,
            ),
            Finding("oxlint", "Parse error", "src/broken.ts"),
        )),
    )
    log = (tools.parent / "logs/lint.log").read_text(encoding="utf-8")
    assert (
        "src/masked.ts:2:7: Unexpected use of '&'. [Error/eslint(no-bitwise)]"
        in log
    )
    assert "src/broken.ts: Parse error [Warning/oxlint]" in log
    (linted,) = (
        call for call in calls(tools) if "oxlint.config.mjs --config" in call
    )
    assert "--format=json src/masked.ts" in linted
    assert "--untyped" not in linted
    assert "README.md" not in linted
    generated = tools / "node_modules/.cache/standards/oxlint.config.mjs"
    assert "typeAware: false" in generated.read_text(encoding="utf-8")
    assert lint_env(tools) == ("/tools/tsgolint ",)
    assert FrozenList(tools_folder(str(STANDARDS)).iterdir()) == ()


def test_lint_fails_naming_what_oxlint_printed_when_it_is_no_report(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"a.ts": ""})
    monkeypatch.setenv("OXLINT", "Failed to parse the configuration\n")
    monkeypatch.setenv("OXLINT_STATUS", "1")
    assert ran(context(tools), "lint", FrozenList()) == Verdict("failed")
    log = (tools.parent / "logs/lint.log").read_text(encoding="utf-8")
    assert "Failed to parse the configuration" in log


def test_type_aware_lint_runs_tsgolint_through_the_checks_script(
    tools: Path,
) -> None:
    write(tools, {"tsconfig.json": "{}\n", "src/a.ts": ""})
    assert ran(context(tools), "lint", FrozenList()) == Verdict("passed")
    launcher = script(TSGOLINT)
    assert launcher is not None
    assert lint_env(tools) == (f"{launcher} /tools/tsgolint",)
    assert (tools.parent / "logs/tsconfig.json").is_file()
    assert not any(
        path.name.startswith(TSGOLINT) for path in tools.parent.rglob("*")
    )


def test_type_aware_lint_scopes_the_root_program_for_tsgolint(
    tools: Path,
) -> None:
    write(
        tools,
        {
            "tsconfig.json": "{}\n",
            "packages/a/tsconfig.json": "{}\n",
            "packages/a/src/a.ts": "",
        },
    )
    assert ran(context(tools), "lint", FrozenList()) == Verdict("passed")
    scoped = FrozenList(call for call in calls(tools) if "effect-tsgo" in call)
    assert FrozenList(flag for *_, flag in map(str.split, scoped)) == (
        "--listFilesOnly",
        "--showConfig",
    )


def test_lint_reports_an_exception_no_lint_problem_matches(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "src/a.ts": "",
            "exceptions.toml": entry("src/a.ts", "lint/eslint/no-bitwise"),
        },
    )
    monkeypatch.setenv("FILES", "src/a.ts\n")
    verdict = ran(context(tools), "lint", FrozenList())
    assert verdict.status == "failed"
    (finding,) = verdict.findings
    assert finding.rule == "stale-exception"
    assert finding.path == "exceptions.toml"
    assert "src/a.ts, lint/eslint/no-bitwise" in finding.message
    log = (tools.parent / "logs/lint.log").read_text(encoding="utf-8")
    assert "exceptions.toml (src/a.ts, lint/eslint/no-bitwise)" in log


def test_lint_skips_naming_the_fix_when_typescript_measure_is_missing(
    tools: Path,
) -> None:
    write(
        tools,
        {
            "tsconfig.json": "{}\n",
            "package.json": json.dumps({"workspaces": ["packages/*"]}),
            "packages/ui/package.json": json.dumps({
                "name": "ui",
                "standards": {"layer": "ui"},
            }),
            "packages/ui/src/a.tsx": "",
        },
    )
    verdict = ran(context(tools), "lint", FrozenList())
    assert verdict.status == "skipped"
    assert verdict.reason == "typescript-measure not installed"
    assert_names_the_fix(f"{verdict.reason}; fix: {verdict.fix}")


def ends(call: str, *argv: str) -> bool:
    return call.endswith(f" {' '.join(argv)}")


def knip_calls(project: Path) -> FrozenList[str]:
    return FrozenList(call for call in calls(project) if "knip.js" in call)


def test_unused_reports_the_issues_in_knip_json(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"package.json": "{}\n", "src/a.ts": ""})
    monkeypatch.setenv("KNIP", KNIP_REPORT)
    monkeypatch.setenv(
        "KNIP_TEXT", "Unused exports (2)\nlower  src/a.ts:3:14\n"
    )
    monkeypatch.setenv("KNIP_STATUS", "1")
    verdict = ran(context(tools), "unused", FrozenList())
    assert verdict == Verdict("failed", findings=UNUSED_FINDINGS)
    (call,) = knip_calls(tools)
    report = (tools.parent / "logs/knip.json").as_posix()
    assert ends(
        call,
        "--no-progress",
        "--reporter",
        "symbols",
        "--production",
        "--reporter",
        "json",
        "--output-file",
        f"json={report}",
        "--reporter",
        HINTS_REPORTER,
        "--output-file",
        f"{HINTS_REPORTER}={report.removesuffix('.json')}.hints.json",
        "--config",
        "node_modules/.cache/standards/knip.json",
    )
    written = tools / "node_modules/.cache/standards/knip.json"
    config = decode_json(
        written.read_text(encoding="utf-8"), dict[str, JsonValue]
    )
    assert required(config, "includeEntryExports") is True
    assert "stryker" not in json.dumps(config)
    log = (tools.parent / "logs/unused.log").read_text(encoding="utf-8")
    assert "lower  src/a.ts:3:14" in log
    monkeypatch.setenv("KNIP", NO_ISSUES)
    monkeypatch.setenv("KNIP_STATUS", "0")
    assert ran(context(tools), "unused", FrozenList()) == Verdict("passed")


def test_unused_fails_naming_what_knip_printed_without_a_report(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"package.json": "{}\n"})
    monkeypatch.setenv("KNIP_TEXT", "ERROR: Unable to load the config\n")
    monkeypatch.setenv("KNIP_STATUS", "2")
    assert ran(context(tools), "unused", FrozenList()) == Verdict("failed")
    log = (tools.parent / "logs/unused.log").read_text(encoding="utf-8")
    assert "Unable to load the config" in log
    monkeypatch.setenv("KNIP_STATUS", "1")
    monkeypatch.setenv("KNIP_NO_REPORT", "1")
    assert ran(context(tools), "unused", FrozenList()) == Verdict("failed")
    monkeypatch.delenv("KNIP_NO_REPORT")
    monkeypatch.setenv("KNIP", "not json")
    verdict = ran(context(tools), "unused", FrozenList())
    assert verdict.status == "failed"
    assert not verdict.findings


@pytest.mark.parametrize("kept", [False, True])
def test_knip_reads_the_fallback_stryker_config_when_the_project_has_none(
    tools: Path, *, kept: bool
) -> None:
    write(
        tools,
        {
            "package.json": "{}\n",
            "node_modules/@stryker-mutator/core/package.json": "{}\n",
            **({".stryker.conf.mjs": "export default {};\n"} if kept else {}),
        },
    )
    assert ran(context(tools), "unused", FrozenList()) == Verdict("passed")
    written = tools / "node_modules/.cache/standards/knip.json"
    config = decode_json(
        written.read_text(encoding="utf-8"), dict[str, JsonValue]
    )
    fallback = tools / "node_modules/.cache/standards/stryker-fallback.json"
    assert fallback.is_file() is not kept
    if kept:
        assert "stryker" not in json.dumps(config)
        return
    workspaces = required(config, "workspaces")
    assert isinstance(workspaces, dict)
    assert required(workspaces, ".") == {
        "entry": [],
        "stryker": {
            "config": ["node_modules/.cache/standards/stryker-fallback.json"]
        },
    }
    standard = STANDARDS / "packages/typescript/config/stryker.config.json"
    assert fallback.read_bytes() == standard.read_bytes()


def test_unused_tests_reports_knip_issues_and_names_no_finding_matches(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "package.json": "{}\n",
            "exceptions.toml": entry("package.json", "unused", "a Rust tool")
            + 'names = ["cargo"]\n',
        },
    )
    monkeypatch.setenv("KNIP_TESTS", KNIP_REPORT)
    monkeypatch.setenv("KNIP_HINTS", HINTS)
    monkeypatch.setenv("KNIP_STATUS", "1")
    verdict = ran(context(tools), "unused-tests", FrozenList())
    stale = Finding(
        "stale-exception",
        (
            "(package.json) unused name `cargo` matches no finding; fix:"
            " remove it from `names`"
        ),
        "exceptions.toml",
    )
    assert verdict == Verdict(
        "failed", findings=FrozenList((*UNUSED_FINDINGS, stale))
    )
    (call,) = knip_calls(tools)
    assert "--production" not in call
    assert call.endswith(
        " --config node_modules/.cache/standards/knip-tests.json"
    )
    written = tools / "node_modules/.cache/standards/knip-tests.json"
    config = decode_json(
        written.read_text(encoding="utf-8"), dict[str, JsonValue]
    )
    assert required(config, "workspaces") == {
        ".": {"ignoreBinaries": ["cargo"], "ignoreDependencies": ["cargo"]}
    }
    log = (tools.parent / "logs/unused-tests.log").read_text(encoding="utf-8")
    assert "exceptions.toml (package.json): unused name `cargo`" in log


def test_unused_tests_audits_an_unused_exception_against_both_reports(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "package.json": "{}\n",
            "src/a.ts": "",
            "exceptions.toml": entry("src/*.ts", "unused"),
        },
    )
    verdict = ran(context(tools), "unused-tests", FrozenList())
    assert verdict.status == "failed"
    (finding,) = verdict.findings
    assert finding.rule == "stale-exception"
    assert "src/*.ts, unused" in finding.message
    tests, production, audit = knip_calls(tools)
    assert tests.endswith("knip-tests.json")
    logs = (tools.parent / "logs").as_posix()
    assert ends(
        production,
        "--no-progress",
        "--production",
        "--no-exit-code",
        "--reporter",
        "json",
        "--output-file",
        f"json={logs}/knip-audit.json",
        "--reporter",
        HINTS_REPORTER,
        "--output-file",
        f"{HINTS_REPORTER}={logs}/knip-audit.hints.json",
        "--config",
        "node_modules/.cache/standards/knip-audit.json",
    )
    assert ends(
        audit,
        "--no-progress",
        "--no-exit-code",
        "--reporter",
        "json",
        "--output-file",
        f"json={logs}/knip-tests-audit.json",
        "--reporter",
        HINTS_REPORTER,
        "--output-file",
        f"{HINTS_REPORTER}={logs}/knip-tests-audit.hints.json",
        "--config",
        "node_modules/.cache/standards/knip-tests-audit.json",
    )
    monkeypatch.setenv("KNIP_AUDIT", KNIP_REPORT)
    write(tools, {"exceptions.toml": entry("src/a.ts", "unused")})
    assert ran(context(tools), "unused-tests", FrozenList()) == Verdict(
        "passed"
    )


def test_unused_tests_fails_on_a_name_matching_no_finding_alone(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "package.json": "{}\n",
            "exceptions.toml": entry("package.json", "unused", "a Rust tool")
            + 'names = ["cargo"]\n',
        },
    )
    monkeypatch.setenv("KNIP_HINTS", HINTS)
    verdict = ran(context(tools), "unused-tests", FrozenList())
    assert verdict.status == "failed"
    (finding,) = verdict.findings
    assert finding.rule == "stale-exception"
    assert "unused name `cargo` matches no finding" in finding.message


def test_lint_reports_the_layer_imports_the_import_config_finds(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "package.json": json.dumps({"workspaces": ["packages/*"]}),
            "packages/core/package.json": json.dumps({
                "name": "core",
                "standards": {"layer": "core"},
            }),
            "packages/core/src/a.ts": "",
        },
    )
    restricted = Finding(
        "eslint(no-restricted-imports)",
        "'node:fs' import is restricted from being used.",
        "packages/core/src/a.ts",
        1,
    )
    monkeypatch.setenv(
        "OXLINT_IMPORTS",
        json.dumps({
            "diagnostics": [
                {
                    "message": restricted.message,
                    "code": restricted.rule,
                    "severity": "error",
                    "filename": restricted.path,
                    "labels": [{"span": {"line": 1, "column": 1}}],
                }
            ]
        }),
    )
    monkeypatch.setenv("OXLINT_IMPORTS_STATUS", "1")
    verdict = ran(context(tools), "lint", FrozenList())
    assert verdict == Verdict("failed", findings=FrozenList((restricted,)))
    main, imports = (call for call in calls(tools) if " --format=json " in call)
    assert main.endswith(" --format=json packages/core/src/a.ts")
    assert imports.endswith(
        " --format=json --no-error-on-unmatched-pattern packages/core/src/a.ts"
    )


def test_lint_passes_an_exception_the_audit_report_finds_a_problem_for(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        tools,
        {
            "src/a.ts": "",
            "exceptions.toml": entry("src/a.ts", "lint/eslint/no-bitwise"),
        },
    )
    monkeypatch.setenv("FILES", "src/a.ts\n")
    monkeypatch.setenv(
        "OXLINT_AUDIT",
        json.dumps({
            "diagnostics": [
                {
                    "message": "Unexpected use of '&'.",
                    "code": "eslint(no-bitwise)",
                    "severity": "error",
                    "filename": "src/a.ts",
                    "labels": [{"span": {"line": 1, "column": 1}}],
                }
            ]
        }),
    )
    monkeypatch.setenv("OXLINT_AUDIT_STATUS", "1")
    assert ran(context(tools), "lint", FrozenList()) == Verdict("passed")
    monkeypatch.setenv("OXLINT_AUDIT_STATUS", "2")
    assert ran(context(tools), "lint", FrozenList()).status == "failed"


@pytest.mark.parametrize("kept", [False, True])
def test_lint_extends_the_project_oxlint_config_when_it_keeps_one(
    tools: Path, *, kept: bool
) -> None:
    write(
        tools,
        {"src/a.ts": "", **({OXLINT_NAME: OXLINT_CONFIG} if kept else {})},
    )
    assert ran(context(tools), "lint", FrozenList()) == Verdict("passed")
    generated = tools / "node_modules/.cache/standards/oxlint.config.mjs"
    project = (tools / OXLINT_NAME).resolve().as_uri()
    assert (project in generated.read_text(encoding="utf-8")) is kept


@pytest.fixture
def measure(tools: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tools.parent / "bin"
    write(folder, {"typescript-measure": MEASURE})
    (folder / "typescript-measure").chmod(0o755)
    monkeypatch.setenv("MEASURED", "")
    return tools


def record(path: str, line: int, layer: str, **fields: str | int) -> str:
    return json.dumps({
        "layer": layer,
        "root": ".",
        "path": path,
        "line": line,
        **fields,
    })


def measure_calls(project: Path) -> FrozenList[str]:
    return FrozenList(call for call in calls(project) if call.startswith(". "))


def test_the_measure_units_report_what_the_measurements_show(
    measure: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(measure, {"package.json": SHELL_MANIFEST, "src/a.ts": ""})
    monkeypatch.setenv(
        "MEASURED",
        "\n".join((
            record(
                "src/a.ts", 3, "core", export="run", api="reaches `Promise`"
            ),
            record("src/a.ts", 5, "shell", function="decide", decisions=4),
        )),
    )
    found = {
        check: ran(context(measure), check, FrozenList())
        for check in ("api", "shell", "shell-share", "entry")
    }
    assert found == {
        "api": Verdict(
            "failed",
            findings=FrozenList((
                Finding(
                    "api",
                    "`run` reaches `Promise`; the core's API takes only data",
                    "src/a.ts",
                    3,
                ),
            )),
        ),
        "shell": Verdict(
            "failed",
            findings=FrozenList((
                Finding(
                    "shell",
                    f"the shell function `decide` makes 4 decisions (limit 2){shell.MOVE}",
                    "src/a.ts",
                    5,
                ),
            )),
        ),
        "shell-share": Verdict("passed"),
        "entry": Verdict(
            "failed",
            findings=FrozenList((
                Finding(
                    "entry",
                    ". requires one NodeRuntime.runMain",
                    "package.json",
                ),
            )),
        ),
    }
    (call,) = measure_calls(measure)
    _, layers = call.split()
    assert layers.endswith("/layers.json")
    log = (measure.parent / "logs/api.log").read_text(encoding="utf-8")
    assert log.endswith("Found 1 issues\n")


def test_the_measure_units_report_an_exception_no_measurement_matches(
    measure: Path,
) -> None:
    write(
        measure, {"src/a.ts": "", "exceptions.toml": entry("src/a.ts", "api")}
    )
    verdict = ran(context(measure), "api", FrozenList())
    assert verdict.status == "failed"
    (finding,) = verdict.findings
    assert finding.rule == "stale-exception"
    assert finding.path == "exceptions.toml"


def test_the_measure_units_skip_naming_the_fix_without_typescript_measure(
    tools: Path,
) -> None:
    write(tools, {"src/a.ts": ""})
    for check in ("api", "shell", "shell-share", "entry"):
        verdict = ran(context(tools), check, FrozenList())
        assert verdict.status == "skipped"
        assert verdict.reason == "typescript-measure not installed"
        assert_names_the_fix(f"{verdict.reason}; fix: {verdict.fix}")


def test_a_measurement_that_fails_fails_the_unit_naming_its_output(
    measure: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(measure, {"src/a.ts": ""})
    monkeypatch.setenv("MEASURED", "src/a.ts: compiler crashed\n")
    monkeypatch.setenv("MEASURE_STATUS", "1")
    assert ran(context(measure), "api", FrozenList()) == Verdict("failed")
    log = (measure.parent / "logs/api.log").read_text(encoding="utf-8")
    assert "compiler crashed" in log


def test_inputs_that_change_while_measuring_fail_the_unit(
    measure: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(measure, {"src/a.ts": ""})
    monkeypatch.setenv("DRIFT", str(measure / "src/a.ts"))
    assert ran(context(measure), "shell", FrozenList()) == MEASURED
    log = (measure.parent / "logs/shell.log").read_text(encoding="utf-8")
    assert "measurement inputs changed since the check began" in log


def test_a_source_workspace_proves_its_tests_are_outside_the_program(
    measure: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        measure, {"tsconfig.json": "{}\n", "src/a.ts": "", "src/a.test.ts": ""}
    )
    given = context(measure)
    sources = unit(given, "api").sources
    assert sources is not None
    assert sources.host.endswith(":sensitive")
    assert sources.available(given)
    assert not sources.proven(given)
    monkeypatch.setenv("WITNESSED", "1")
    assert ran(given, "api", FrozenList()) == Verdict("passed")
    (call,) = measure_calls(measure)
    *_, tests = call.split()
    assert Path(tests).read_bytes() == b"src/a.test.ts\0"
    listed = Path(tests).with_name("listed").read_bytes()
    assert listed.split(b"\0") == [
        b"src/a.test.ts",
        b"src/a.ts",
        b"tsconfig.json",
        b"",
    ]
    assert sources.proven(given)
    write(measure, {"src/b.ts": ""})
    assert not sources.proven(context(measure))


def test_a_project_with_more_than_one_compiler_config_has_no_source_proof(
    measure: Path,
) -> None:
    write(
        measure,
        {
            "tsconfig.json": "{}\n",
            "tools/jsconfig.json": "{}\n",
            "node_modules/x/tsconfig.json": "{}\n",
            "src/a.test.ts": "",
        },
    )
    given = context(measure)
    sources = unit(given, "shell").sources
    assert sources is not None
    assert not sources.available(given)
    assert ran(given, "shell", FrozenList()).status == "passed"
    (call,) = measure_calls(measure)
    assert len(call.split()) == 2
    (measure / "tools/jsconfig.json").unlink()
    assert sources.available(context(measure))
    (measure / "tsconfig.json").unlink()
    assert unit(context(measure), "shell").sources is None


NPX = """\
#!/bin/sh
printf 'npx %s\\n' "$*" >>"$CALLS"
case "$*" in
*vitest*)
	for argument; do
		case $argument in
		--outputFile.json=*) report=${argument#--outputFile.json=} ;;
		esac
	done
	[ -z "${VITEST_REPORT:-}" ] || printf '%s' "$VITEST_REPORT" >"$report"
	printf 'vitest printed\\n'
	exit "${VITEST_STATUS:-0}" ;;
*stryker*)
	report=$(sed -n 's/.*jsonReporter: { fileName: "\\([^"]*\\)".*/\\1/p' "$4")
	case $4 in
	*audit*)
		printf '%s' "$STRYKER_AUDIT" >"$report"
		printf '%s' "$STRYKER_SCOPE" >"$report.files.json"
		printf 'stryker audited\\n'
		exit "${STRYKER_AUDIT_STATUS:-0}" ;;
	esac
	[ -z "${STRYKER_REPORT:-}" ] || printf '%s' "$STRYKER_REPORT" >"$report"
	printf 'stryker printed\\n'
	exit "${STRYKER_STATUS:-0}" ;;
esac
"""
VITEST_REPORT = """{
  "numTotalTests": 3,
  "success": false,
  "testResults": [
    {
      "name": "{root}/src/a.test.ts",
      "status": "failed",
      "message": "",
      "assertionResults": [
        {
          "ancestorTitles": ["greet"],
          "fullName": "greet names the guest",
          "status": "failed",
          "title": "names the guest",
          "failureMessages": [
            "AssertionError: expected 'Hi' to be 'Hello'\\n    at src/a.test.ts:4:3"
          ],
          "location": {"line": 3, "column": 2}
        },
        {
          "fullName": "greet passes",
          "status": "passed",
          "failureMessages": []
        }
      ]
    },
    {
      "name": "{root}/src/b.test.ts",
      "status": "failed",
      "message": "Failed to load url ./missing.ts\\nin src/b.test.ts",
      "assertionResults": []
    },
    {
      "name": "{root}/src/c.test.ts",
      "status": "passed",
      "message": "",
      "assertionResults": [
        {"fullName": "c passes", "status": "passed", "failureMessages": []}
      ]
    }
  ]
}"""
TEST_FINDINGS = FrozenList((
    Finding(
        "vitest",
        "greet names the guest: AssertionError: expected 'Hi' to be 'Hello'",
        "src/a.test.ts",
        3,
    ),
    Finding("vitest", "Failed to load url ./missing.ts", "src/b.test.ts"),
))


def mutant(status: str, line: int, **fields: str) -> JsonValue:
    return {
        "id": str(line),
        "mutatorName": "EqualityOperator",
        "status": status,
        "location": {
            "start": {"line": line, "column": 1},
            "end": {"line": line, "column": 9},
        },
        **fields,
    }


def stryker_report(files: Mapping[str, Sequence[JsonValue]]) -> str:
    return json.dumps({
        "schemaVersion": "2",
        "thresholds": {"high": 100, "low": 100},
        "files": {
            path: {"language": "typescript", "source": "", "mutants": mutants}
            for path, mutants in files.items()
        },
    })


@pytest.fixture
def npx(tools: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tools.parent / "bin"
    write(folder, {"npx": NPX})
    (folder / "npx").chmod(0o755)
    for name in ("VITEST_REPORT", "STRYKER_REPORT"):
        monkeypatch.setenv(name, "")
    write(
        tools,
        {
            "package.json": "{}\n",
            "node_modules/vitest/package.json": "{}\n",
            "node_modules/@stryker-mutator/core/package.json": "{}\n",
            "src/a.ts": "export const a = (b: number) => b === 1;\n",
        },
    )
    return tools


def npx_calls(project: Path) -> FrozenList[str]:
    return FrozenList(
        call.removeprefix("npx ")
        for call in calls(project)
        if call.startswith("npx ")
    )


@pytest.mark.parametrize(
    ("check", "mode"), [("test", "fast"), ("test-release", "full")]
)
def test_the_tests_report_the_failures_in_vitest_json(
    npx: Path, monkeypatch: pytest.MonkeyPatch, check: str, mode: str
) -> None:
    root = npx.resolve().as_posix()
    monkeypatch.setenv("VITEST_REPORT", VITEST_REPORT.replace("{root}", root))
    monkeypatch.setenv("VITEST_STATUS", "1")
    verdict = ran(context(npx), check, FrozenList())
    assert verdict == Verdict("failed", findings=TEST_FINDINGS)
    report = (npx.parent / f"logs/{check}.json").as_posix()
    assert npx_calls(npx) == (
        (
            "--no-install vitest run"
            " --config=node_modules/.cache/standards/vitest.config.ts"
            f" --mode {mode} --reporter=verbose --reporter=json"
            f" --outputFile.json={report} --includeTaskLocation"
        ),
    )
    for name in ("vitest.config.ts", "vitest.setup.ts"):
        copied = npx / "node_modules/.cache/standards" / name
        standard = STANDARDS / "packages/typescript/config" / name
        assert copied.read_bytes() == standard.read_bytes()
    log = (npx.parent / f"logs/{check}.log").read_text(encoding="utf-8")
    assert "vitest printed" in log
    monkeypatch.setenv("VITEST_STATUS", "0")
    monkeypatch.setenv("VITEST_REPORT", '{"testResults": []}')
    assert ran(context(npx), check, FrozenList()) == Verdict("passed")
    monkeypatch.setenv("VITEST_REPORT", VITEST_REPORT.replace("{root}", root))
    _ = ran(context(npx), check, FrozenList())
    monkeypatch.setenv("VITEST_STATUS", "1")
    monkeypatch.setenv("VITEST_REPORT", "")
    assert ran(context(npx), check, FrozenList()) == Verdict("failed")


@pytest.mark.parametrize("kept", ["vitest.config.mts", "vite.config.ts"])
def test_the_tests_run_on_a_vitest_config_the_project_keeps(
    npx: Path, kept: str
) -> None:
    write(npx, {kept: "export default {};\n"})
    assert ran(context(npx), "test", FrozenList()) == Verdict("passed")
    (call,) = npx_calls(npx)
    assert "--config" not in call
    assert not (npx / "node_modules/.cache/standards").exists()


def test_the_tests_fail_naming_a_vitest_report_they_cannot_read(
    npx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VITEST_REPORT", '{"testResults": 3}')
    monkeypatch.setenv("VITEST_STATUS", "1")
    verdict = ran(context(npx), "test", FrozenList())
    assert verdict.status == "failed"
    assert not verdict.findings
    log = (npx.parent / "logs/test.log").read_text(encoding="utf-8")
    assert "test: " in log
    monkeypatch.setenv("VITEST_REPORT", "")
    assert ran(context(npx), "test", FrozenList()) == Verdict("failed")


def test_mutation_is_declared_skipped_without_a_package_manifest(
    npx: Path,
) -> None:
    (npx / "package.json").unlink()
    assert unit(context(npx), "mutation").run == NO_MANIFEST
    assert NO_MANIFEST.status == "skipped"
    assert NO_MANIFEST.fix is None
    assert not npx_calls(npx)


def test_tests_and_mutation_skip_naming_the_fix_without_their_tools(
    npx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    removed = npx / "node_modules"
    for path in sorted(removed.rglob("*"), reverse=True):
        _ = path.unlink() if path.is_file() else path.rmdir()
    expected = {
        "test": NO_VITEST,
        "test-release": NO_VITEST,
        "mutation": NO_STRYKER,
    }
    for check, skipped in expected.items():
        assert ran(context(npx), check, FrozenList()) == skipped
        assert skipped.status == "skipped"
        assert_names_the_fix(f"{skipped.reason}; fix: {skipped.fix}")
    assert not npx_calls(npx)
    write(
        npx,
        {
            "node_modules/vitest/package.json": "{}\n",
            "node_modules/@stryker-mutator/core/package.json": "{}\n",
        },
    )
    monkeypatch.setenv("PATH", str(npx / "nowhere"))
    for check in expected:
        assert ran(context(npx), check, FrozenList()) == NO_NODE


def generated_config(project: Path, name: str) -> str:
    written = project / "node_modules/.cache/standards" / name
    return written.read_text(encoding="utf-8")


def test_mutation_reports_the_mutants_the_stryker_report_shows(
    npx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = npx.resolve().as_posix()
    monkeypatch.setenv(
        "STRYKER_REPORT",
        stryker_report({
            f"{root}/src/a.ts": [
                mutant("Survived", 1, replacement="b !== 1"),
                mutant("NoCoverage", 2),
                mutant("Killed", 3),
                mutant("Timeout", 4),
            ],
            "src/b.ts": [mutant("Killed", 1)],
        }),
    )
    monkeypatch.setenv("STRYKER_STATUS", "1")
    verdict = ran(context(npx), "mutation", FrozenList())
    assert verdict == Verdict(
        "failed",
        findings=FrozenList((
            Finding(
                "stryker/Survived",
                "EqualityOperator mutant survived: b !== 1",
                "src/a.ts",
                1,
            ),
            Finding(
                "stryker/NoCoverage",
                "EqualityOperator mutant ran under no test",
                "src/a.ts",
                2,
            ),
        )),
    )
    report = (npx.parent / "logs/stryker.json").as_posix()
    (call,) = npx_calls(npx)
    assert call == (
        "--no-install stryker run node_modules/.cache/standards/stryker.config.mjs"
    )
    config = generated_config(npx, "stryker.config.mjs")
    standard = (
        STANDARDS / "packages/typescript/config/stryker.config.json"
    ).as_uri()
    assert f'import config from "{standard}"' in config
    assert 'configFile: "node_modules/.cache/standards/vitest.config.ts"' in (
        config
    )
    assert f'jsonReporter: {{ fileName: "{report}" }}' in config
    log = (npx.parent / "logs/mutation.log").read_text(encoding="utf-8")
    assert "stryker printed" in log
    monkeypatch.setenv("STRYKER_REPORT", stryker_report({"src/a.ts": []}))
    monkeypatch.setenv("STRYKER_STATUS", "0")
    assert ran(context(npx), "mutation", FrozenList()) == Verdict("passed")


@pytest.mark.parametrize("kept", ["stryker.conf.json", ".stryker.config.mjs"])
def test_mutation_wraps_the_stryker_config_the_project_keeps(
    npx: Path, monkeypatch: pytest.MonkeyPatch, kept: str
) -> None:
    write(npx, {kept: '{"testRunner": "vitest"}\n'})
    monkeypatch.setenv("STRYKER_REPORT", stryker_report({}))
    assert ran(context(npx), "mutation", FrozenList()) == Verdict("passed")
    config = generated_config(npx, "stryker.config.mjs")
    assert f'import config from "{(npx / kept).resolve().as_uri()}"' in config
    assert ("configFile" in config) is kept.endswith(".json")


@pytest.mark.parametrize("status", ["1", "2"])
def test_mutation_fails_without_a_report_and_audits_nothing(
    npx: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    write(npx, {"exceptions.toml": entry("src/a.ts", "mutation")})
    monkeypatch.setenv("STRYKER_STATUS", status)
    if status == "2":
        monkeypatch.setenv("STRYKER_REPORT", stryker_report({}))
    assert ran(context(npx), "mutation", FrozenList()) == Verdict("failed")
    assert len(npx_calls(npx)) == 1
    monkeypatch.setenv("STRYKER_STATUS", "0")
    monkeypatch.setenv("STRYKER_REPORT", "not json")
    verdict = ran(context(npx), "mutation", FrozenList())
    assert verdict.status == "failed"
    assert not verdict.findings


@pytest.mark.parametrize("live", [True, False])
def test_mutation_audits_an_exception_against_every_mutant(
    npx: Path, monkeypatch: pytest.MonkeyPatch, *, live: bool
) -> None:
    write(npx, {"exceptions.toml": entry("src/a.ts", "mutation")})
    monkeypatch.setenv("STRYKER_REPORT", stryker_report({}))
    monkeypatch.setenv(
        "STRYKER_AUDIT",
        stryker_report({
            "src/a.ts": [mutant("Survived" if live else "Killed", 1)]
        }),
    )
    monkeypatch.setenv("STRYKER_SCOPE", '["src/a.ts"]')
    verdict = ran(context(npx), "mutation", FrozenList())
    _, audit = npx_calls(npx)
    assert audit == (
        "--no-install stryker run node_modules/.cache/standards/stryker.audit.mjs"
        " --logLevel info --fileLogLevel off"
    )
    scope = npx / "node_modules/.cache/standards/stryker-scope.config.mjs"
    standard = STANDARDS / "packages/typescript/config/stryker-scope.config.mjs"
    assert scope.read_bytes() == standard.read_bytes()
    report = (npx.parent / "logs/stryker-audit.json").as_posix()
    config = generated_config(npx, "stryker.audit.mjs")
    assert f'jsonReporter: {{ fileName: "{report}" }}' in config
    if live:
        assert verdict == Verdict("passed")
        return
    assert verdict.status == "failed"
    (finding,) = verdict.findings
    assert finding.rule == "stale-exception"
    assert finding.message.startswith("(src/a.ts, mutation)")


def test_mutation_fails_naming_what_an_audit_without_a_report_printed(
    npx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(npx, {"exceptions.toml": entry("src/a.ts", "mutation")})
    monkeypatch.setenv("STRYKER_REPORT", stryker_report({}))
    monkeypatch.setenv("STRYKER_AUDIT", "")
    monkeypatch.setenv("STRYKER_SCOPE", "")
    monkeypatch.setenv("STRYKER_AUDIT_STATUS", "1")
    assert ran(context(npx), "mutation", FrozenList()) == Verdict("failed")
    log = (npx.parent / "logs/mutation.log").read_text(encoding="utf-8")
    assert "stryker audited" in log


def test_mutation_mutates_the_selected_packages_and_credits_the_clean_ones(
    npx: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert unit(context(npx), "mutation").scope == "project"
    kept = stryker_report({"packages/a/src/old.ts": []})
    write(
        npx,
        {
            **WORKSPACE,
            "packages/b/package.json": json.dumps({"name": "b"}),
            "packages/b/src/z.ts": "export const z = 1;\n",
            "reports/stryker-incremental-packages-a.json": kept,
        },
    )
    assert unit(context(npx), "mutation").scope == "packages"
    monkeypatch.setenv(
        "STRYKER_REPORT",
        stryker_report({
            "packages/a/src/x.ts": [mutant("Killed", 1)],
            "src/y.ts": [mutant("Survived", 1)],
        }),
    )
    monkeypatch.setenv("STRYKER_STATUS", "1")
    selected = FrozenList((".", "packages/a"))
    verdict = ran(context(npx), "mutation", selected)
    assert (verdict.status, verdict.passed) == ("failed", ("packages/a",))
    config = generated_config(npx, "stryker.config.mjs")
    assert '...["!packages/b/src/z.ts"]]' in config
    cache = npx / "node_modules/.cache/standards/stryker-incremental.json"
    merged = decode_json(cache.read_text(encoding="utf-8"), Incremental)
    assert merged.files == decode_json(kept, Incremental).files
    for name, path in (
        ("stryker-incremental-packages-a.json", "packages/a/src/x.ts"),
        ("stryker-incremental.json", "src/y.ts"),
    ):
        written = (npx / "reports" / name).read_text(encoding="utf-8")
        assert FrozenList(decode_json(written, Incremental).files) == (path,)
    write(npx, {"exceptions.toml": entry("packages/a/src/x.ts", "mutation")})
    monkeypatch.setenv("STRYKER_AUDIT_STATUS", "1")
    verdict = ran(context(npx), "mutation", selected)
    assert (verdict.status, verdict.passed) == ("failed", ())


UVX = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
exit 0
"""


def test_slop_scans_tsx_files_with_tsx_twins_of_the_rules(tools: Path) -> None:
    write(tools.parent / "bin", {"uvx": UVX})
    (tools.parent / "bin/uvx").chmod(0o755)
    write(tools, {"src/a.ts": "", "src/view.tsx": ""})
    given = context(tools)
    assert ran(given, "slop", FrozenList()) == Verdict("passed")
    scripts, tsx = calls(tools)
    standard = STANDARDS / "packages/typescript/config/slop"
    twins = Path(given.logs, "slop-tsx")
    assert f"--config {(standard / 'sgconfig.yml').as_posix()} " in scripts
    assert scripts.endswith("-- src/a.ts src/view.tsx")
    assert f"--config {(twins / 'sgconfig.yml').as_posix()} " in tsx
    assert tsx.endswith("-- src/view.tsx")
    rule = (twins / "rules/schema-any.yml").read_text(encoding="utf-8")
    assert "\nlanguage: tsx\n" in rule
