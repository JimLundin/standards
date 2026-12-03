import pytest

from checks.core.tsgolint import ScopeInputs, compiler_scope
from checks.core.values import InvalidInputError

CONFIG = "tsconfig.merged.json"
INCLUDED = "included.json"
RESOLVED = "resolved.json"
BOTH = "Compiler scope requires both the included files and resolved config"


def test_a_compiler_scope_holds_the_config_and_both_evidence_paths() -> None:
    assert compiler_scope(CONFIG, INCLUDED, RESOLVED) == ScopeInputs(
        merged_path=CONFIG, included=INCLUDED, resolved=RESOLVED
    )


@pytest.mark.parametrize("absent", [None, ""])
def test_no_evidence_gives_no_compiler_scope(absent: str | None) -> None:
    assert compiler_scope(CONFIG, absent, absent) is None


@pytest.mark.parametrize(
    ("included", "resolved"),
    [(INCLUDED, None), (None, RESOLVED), (INCLUDED, ""), ("", RESOLVED)],
)
def test_half_the_evidence_is_refused(
    included: str | None, resolved: str | None
) -> None:
    with pytest.raises(InvalidInputError) as refused:
        _ = compiler_scope(CONFIG, included, resolved)
    assert str(refused.value) == BOTH
