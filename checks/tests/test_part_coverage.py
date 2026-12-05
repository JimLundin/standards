import hashlib

from checks.rules.repository.part_coverage import (
    Gated,
    coverage_version,
    finding,
    gates,
)


def test_coverage_version_hashes_each_path_ended_by_nul() -> None:
    assert coverage_version(("a.py", "b\udcff.py")) == (
        hashlib.sha256(b"a.py\0b\xff.py\0").hexdigest()
    )


def test_the_root_part_gates_its_language_everywhere() -> None:
    root = Gated("python", ".")
    assert gates(root, "tools/run.py")
    assert not gates(root, "crates/web/index.ts")
    assert not gates(Gated("python", "app"), "tools/run.py")


def test_finding_names_the_path_its_language_and_the_fix() -> None:
    assert finding("tools/run.py") == (
        "tools/run.py: is python source that no `[[part]]` in checks.toml"
        " gates; fix: declare a part of that language whose `path` holds it,"
        " or move it into one"
    )
