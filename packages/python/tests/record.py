import shutil
import sys
import tempfile
from pathlib import Path
from typing import Final
lazy from collections.abc import Sequence

from checks.gates import shared
from checks.runtime.process import captured
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.recorded import overlaid
from standards_testkit.recordings import Launcher, Recorder, gated, record
lazy from standards_testkit.catalogued import Case

from tests.cases import CASES, EXAMPLE, RECORDED, SCANS

COMMAND: Final = (
    "(cd packages/python && uv run --frozen -q python -m tests.record)"
)
OUTPUTS: Final = FrozenOrderedDict({
    "ruff.json": FrozenList(("RUFF",)),
    **dict.fromkeys(SCANS, FrozenList(("AST_GREP",))),
    "actionlint.jsonl": FrozenList(("ACTIONLINT", "SHELLCHECK")),
})

LAUNCHERS: Final = FrozenList((Launcher(shared, "captured", captured),))


def example(case: Case) -> FrozenOrderedDict[str, str]:
    return overlaid(EXAMPLE, case.files, case.removed)


def main(chosen: Sequence[str]) -> int:
    scratch = Path(tempfile.mkdtemp(prefix="recorded."))
    recorder = Recorder(example, RECORDED, OUTPUTS, LAUNCHERS)
    cases = FrozenList(
        case for case in CASES if not chosen or case.record in chosen
    )
    names = record(recorder, cases, scratch, gated("python"))
    _ = sys.stdout.write(f"recorded {len(names)} cases in {RECORDED}\n")
    shutil.rmtree(scratch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
