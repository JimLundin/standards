import pytest

from checks.base.schema import InvalidInputError
from checks.rules.typescript.tsgolint import Evidence, compiler_scope

INCLUDED = "included.json"
RESOLVED = "resolved.json"
BOTH = "Compiler scope requires both the included files and resolved config"


def test_a_compiler_scope_holds_both_evidence_paths() -> None:
    assert compiler_scope(INCLUDED, RESOLVED) == Evidence(INCLUDED, RESOLVED)


@pytest.mark.parametrize(
    ("included", "resolved"),
    [
        (None, None),
        ("", ""),
        (INCLUDED, None),
        (None, RESOLVED),
        (INCLUDED, ""),
        ("", RESOLVED),
    ],
)
def test_missing_evidence_is_refused(
    included: str | None, resolved: str | None
) -> None:
    with pytest.raises(InvalidInputError) as refused:
        _ = compiler_scope(included, resolved)
    assert str(refused.value) == BOTH
