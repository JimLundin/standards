from dataclasses import replace
from typing import Final
lazy from collections.abc import Sequence

from checks.base.values import Reason, Verdict
from standards_runtime.collections import FrozenList, FrozenOrderedDict
lazy from checks.base.values import Finding

from standards_rust.rules.rust_layers import Layers

LIBRARY_CHECKS: Final = FrozenList(("core", "api"))
NO_LIBRARIES: Final = Verdict(
    status="passed", reason=Reason(text="no libraries")
)
UNDESCRIBED: Final = Verdict(
    status="skipped",
    reason=Reason(
        text="no libraries, as the Cargo manifests could not be read",
        fix="make each Cargo.toml parse",
    ),
)


def libraries_of(layered: Layers | Verdict) -> FrozenList[str]:
    return layered.libraries if isinstance(layered, Layers) else FrozenList()


def every(verdict: Verdict) -> FrozenOrderedDict[str, Verdict]:
    return FrozenOrderedDict((check, verdict) for check in LIBRARY_CHECKS)


def library_verdicts(
    layered: Layers | Verdict,
) -> FrozenOrderedDict[str, Verdict]:
    if isinstance(layered, Verdict):
        return every(layered)
    if layered.problem is not None:
        return FrozenOrderedDict({
            "core": Verdict(
                status="failed", reason=Reason(text=layered.problem)
            ),
            "api": UNDESCRIBED,
        })
    if not layered.libraries:
        return every(NO_LIBRARIES)
    return FrozenOrderedDict()


def nextest_verdict(
    findings: Sequence[Finding], *, stale: Verdict, retried: bool
) -> Verdict:
    if stale.status != "passed":
        return replace(stale, findings=FrozenList((*findings, *stale.findings)))
    return Verdict(
        status="flaky" if retried else "passed", findings=FrozenList(findings)
    )
