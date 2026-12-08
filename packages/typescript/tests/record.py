import os
import shutil
import sys
import tempfile
from pathlib import Path
lazy from collections.abc import Callable, Sequence

from checks.gates import shared
from checks.runtime.process import appended, captured, run
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.recordings import Launcher, Recorder, gated, record

from standards_typescript.gates import typescript as gate
from tests.behaviours import BEHAVIOURS
from tests.cases import CASES, EXAMPLE, RECORDED, SCANS, laid

COMMAND = (
    "(cd packages/typescript && uv run --frozen -q python -m tests.record)"
)
KNIP = FrozenList(("KNIP",))
OUTPUTS = FrozenOrderedDict({
    **dict.fromkeys(
        (
            "oxlint.json",
            "oxlint-imports.json",
            "oxlint-audit.json",
            "oxlint-audit-files",
            "oxlint-audit-imports.json",
            "oxlint-audit-import-files",
            "oxlint-rules.json",
            "oxlint.project.json",
            "oxlint.standard.json",
            "oxlint.inspection.json",
        ),
        gate.LINT_TOOLS,
    ),
    **dict.fromkeys(
        (
            "knip.json",
            "knip-tests.json",
            "knip-tests.hints.json",
            "knip-audit.json",
            "knip-tests-audit.json",
        ),
        KNIP,
    ),
    "oxfmt.txt": FrozenList(("OXFMT",)),
    "effect-tsgo.txt": FrozenList(("TYPESCRIPT", "EFFECT_TSGO")),
    "measure.jsonl": FrozenList(("TS_MEASURE",)),
    **dict.fromkeys(SCANS, FrozenList(("AST_GREP",))),
})
LAUNCHERS = FrozenList((
    Launcher(gate, "captured", captured),
    Launcher(gate, "appended", appended),
    Launcher(shared, "captured", captured),
))
TIERS = FrozenOrderedDict({"unused-tests": "step", "unused-members": "release"})


def installed(scratch: Path) -> Path:
    template = scratch / "template"
    _ = shutil.copytree(
        EXAMPLE, template, ignore=shutil.ignore_patterns("node_modules")
    )
    done = run(
        "npm",
        "ci",
        "--no-audit",
        "--no-fund",
        "--loglevel=error",
        cwd=str(template),
    )
    if done.returncode:
        raise RuntimeError(done.stderr)
    return template / "node_modules"


def preparing(modules: Path) -> Callable[[Path], None]:
    def prepare(project: Path) -> None:
        _ = shutil.copytree(
            modules,
            project / "node_modules",
            symlinks=True,
            copy_function=os.link,
        )

    return prepare


def main(chosen: Sequence[str]) -> int:
    scratch = Path(tempfile.mkdtemp(prefix="recorded."))
    recorder = Recorder(
        laid, RECORDED, OUTPUTS, LAUNCHERS, TIERS, preparing(installed(scratch))
    )
    cases = FrozenList(
        case
        for case in (*CASES, *BEHAVIOURS.values())
        if not chosen or case.record in chosen
    )
    names = record(recorder, cases, scratch, gated("typescript"))
    _ = sys.stdout.write(f"recorded {len(names)} cases in {RECORDED}\n")
    shutil.rmtree(scratch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
