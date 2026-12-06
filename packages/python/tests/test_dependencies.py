from ordered.types import FrozenOrderedDict

from standards_python.rules.dependencies import distribution, requirement
from tests.texts import (
    dependency_roots,
    entry_points,
    path_sources,
    use_of,
    workspace_names,
    workspace_sourced,
)

SOURCED = """
[tool.uv.sources]
near = { path = "../near" }
Member_One = { workspace = true }
absent = { workspace = true }
split = [{ path = "../split-a" }, { path = "../split-b" }]
remote = { git = "https://example.com/remote" }
"""


def test_dependency_roots_follow_path_and_workspace_sources() -> None:
    members = FrozenOrderedDict({"member-one": "/ws/one", "other": "/ws/x"})
    assert dependency_roots(SOURCED, members) == (
        "../near",
        "/ws/one",
        "../split-a",
        "../split-b",
    )
    assert dependency_roots(None, members) == ()


def test_workspace_sourced() -> None:
    assert workspace_sourced(SOURCED)
    assert not workspace_sourced('[tool.uv.sources]\nx = { path = "x" }\n')
    assert not workspace_sourced(None)
    assert workspace_sourced(
        '[tool.uv.sources]\nx = [{ path = "x" }, { workspace = true }]\n'
    )


def test_path_and_workspace_sources_are_listed_by_distribution() -> None:
    assert path_sources(SOURCED) == (
        ("near", "../near"),
        ("split", "../split-a"),
        ("split", "../split-b"),
    )
    assert workspace_names(SOURCED) == ("member-one", "absent")


def test_distribution_names_are_normalized() -> None:
    assert distribution("Member_One.two--Three") == "member-one-two-three"


def test_a_requirement_names_its_distribution() -> None:
    assert requirement("Some_Lib[extra]>=1; python_version > '3'") == "some-lib"
    assert not requirement(">=1")


REQUIRING = """
[project]
dependencies = ["Run_Time>=1"]
[dependency-groups]
dev = ["dev-only", {include-group = "docs"}]
"""


def test_use_of_tells_a_runtime_from_a_dev_dependency() -> None:
    assert use_of(REQUIRING, "run-time") == "runtime"
    assert use_of(REQUIRING, "dev_only") == "dev"
    assert use_of(REQUIRING, "docs") is None
    assert use_of(None, "run-time") is None


def test_entry_points_name_the_object_each_loads() -> None:
    text = """
[project.entry-points.one]
a = "pkg.mod:OBJECT"
b = "pkg.other:Class.method"
[project.entry-points.two]
c = "pkg.module_only"
"""
    assert entry_points(text) == (("pkg.mod", "OBJECT"), ("pkg.other", "Class"))
