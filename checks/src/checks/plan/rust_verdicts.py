from dataclasses import replace
lazy from collections.abc import Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.plan.declaration import Verdict
from checks.rules.rust.rust_layers import Layers
lazy from checks.base.values import Finding

LIBRARY_CHECKS = FrozenList(("core", "api"))
NO_LIBRARIES = Verdict("passed", "no libraries")
UNDESCRIBED = Verdict(
    "skipped",
    "no libraries, as cargo metadata failed",
    "make cargo metadata pass",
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
            "core": Verdict("failed", layered.problem),
            "api": UNDESCRIBED,
        })
    if not layered.libraries:
        return every(NO_LIBRARIES)
    return FrozenOrderedDict()


def nextest_verdict(
    findings: Sequence[Finding], stale: Verdict, *, retried: bool
) -> Verdict:
    if stale.status != "passed":
        return replace(stale, findings=FrozenList((*findings, *stale.findings)))
    return Verdict(
        "flaky" if retried else "passed", findings=FrozenList(findings)
    )
