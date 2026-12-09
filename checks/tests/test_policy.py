import re
from dataclasses import replace
from functools import partial
from typing import Final
lazy from collections.abc import Container, Iterator, Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.helpers import entry, lines, load

from checks.base.catalog import Family, catalog
from checks.base.comments import Attribute, Comment, Source
from checks.base.exceptions import (
    EXCEPTION_DOCUMENT,
    Issue,
    RuleKey,
    read_python_key,
)
from checks.base.git_index import Snapshot as Taken
from checks.base.schema import Wanted
from checks.base.values import Finding, Outcome, required
from checks.gates.shared import Standard, standard_run, standard_wanted
from checks.rules.repository.comment_rule import file_issues, reshaped
from checks.rules.repository.drift import Configuration, Snapshot, drift
from checks.rules.repository.policy import (
    Policy,
    asked,
    found_in,
    is_source,
    paths,
    snapshot_of,
    source_path,
)
from checks.rules.repository.record_formats import record_format_issues
from checks.rules.repository.suppressions import marker_issues
from checks.runtime import schemas
from checks.runtime.package import Readers
lazy from checks.base.exceptions import Exceptions

STD: Final = "/standards"
TOOLS: Final = FrozenOrderedDict({re.compile(r"# allow"): "linter"})


def numbered(text: str, prefix: str) -> Iterator[tuple[int, str]]:
    yield from (
        (number, line)
        for number, line in enumerate(text.splitlines(), 1)
        if line.startswith(prefix)
    )


def parse(_file: str, text: str) -> Source:
    return Source(
        text,
        FrozenList(Comment(n, "line", line) for n, line in numbered(text, "#")),
        FrozenList(
            Attribute(n, "expect", line.removeprefix("expect"))
            for n, line in numbered(text, "expect(")
        ),
        complete="broken" not in text,
    )


def is_suppression(comment: Comment) -> bool:
    return comment.text.startswith("# allow")


def suppressed(
    parsed: Mapping[str, Source],
) -> FrozenOrderedDict[str, FrozenList[Comment]]:
    return FrozenOrderedDict(
        (file, FrozenList(filter(is_suppression, source.comments)))
        for file, source in parsed.items()
    )


def findings(
    _snapshot: Snapshot, parsed: Mapping[str, Source]
) -> Iterator[Issue]:
    kept = suppressed(parsed)
    for file, source in parsed.items():
        failures = FrozenOrderedDict(
            (comment, reshaped(comment, "doc")) for comment in source.comments
        )
        yield from file_issues(file, source, required(kept, file), failures)
    yield from record_format_issues(
        FrozenOrderedDict(
            (file, FrozenList(n for n, _ in numbered(source.text, "split")))
            for file, source in parsed.items()
        )
    )


def suppressions(
    parsed: Mapping[str, Source], _exceptions: Exceptions
) -> Iterator[Issue]:
    yield from marker_issues(TOOLS, suppressed(parsed))


def defined(rule: str, defined: Container[RuleKey]) -> bool:
    key = read_python_key(rule)
    return not isinstance(key, RuleKey) or key in defined


def drifted(snapshot: Snapshot) -> Iterator[Issue]:
    if snapshot.project.get("tool.cfg") != snapshot.standards.get("tool.cfg"):
        yield drift("tool.cfg", "setting", "differs", "copy the standard's")


def nothing_wanted(_snapshot: Snapshot) -> FrozenList[Wanted]:
    return FrozenList()


RULES: Final = catalog(
    "fake",
    (
        Family("rules", "No banned shapes.", re.compile(r"[a-z-]+")),
        Family("attribute", "No lint fires.", re.compile(r"lint::.+")),
    ),
    defined,
)
FAKE: Final = Configuration(
    FrozenList((".src",)),
    FrozenList(("tool.cfg",)),
    FrozenList(("tool.cfg",)),
    RULES,
    "rules",
)
STANDARD: Final = Standard(
    FAKE, drifted, nothing_wanted, Readers(parse, findings, suppressions)
)
SHARED: Final = FrozenOrderedDict({"tool.cfg": "", f"{STD}/tool.cfg": ""})


def run(policy: Policy, texts: Mapping[str, str]) -> Outcome:
    texts = {**SHARED, **texts}
    held = schemas.staged(
        schemas.KINDS, partial(standard_wanted, policy, STANDARD, texts)
    )
    return standard_run(policy, STANDARD, texts, held)


def checked(
    texts: Mapping[str, str], files: FrozenList[str] | None = None
) -> FrozenList[str]:
    listed = FrozenList(path for path in texts if path != "exceptions.toml")
    return lines(run(Policy(FAKE, STD, files or listed), texts))


def stale(path: str, rule: str) -> str:
    return f"exceptions.toml ({path}, {rule}): matches no finding; fix: remove the entry"


def test_a_source_is_a_file_with_a_reader_s_extension() -> None:
    assert is_source(FAKE, "a.src")
    assert not is_source(FAKE, "a.go")


def test_paths_list_the_project_then_the_shared_resolved_and_definition_files() -> (
    None
):
    policy = Policy(
        FAKE,
        STD,
        FrozenList(("b.src", "README.md", "tool.cfg")),
        FrozenOrderedDict({"lint": "/logs/lint.json"}),
    )
    excepted = load(entry("b.src", "tidy"))
    assert paths(policy, excepted) == (
        "exceptions.toml",
        "tool.cfg",
        "b.src",
        f"{STD}/tool.cfg",
        "/logs/lint.json",
        f"{STD}/rules/tidy.yml",
    )
    at_home = replace(
        policy, configuration=replace(FAKE, home="/home", rule_folder="")
    )
    assert paths(at_home, excepted)[3:] == ("/home/tool.cfg", "/logs/lint.json")


def test_a_clean_project_passes() -> None:
    assert run(Policy(FAKE, STD, FrozenList(("a.src",))), {"a.src": "x\n"}) == (
        Outcome(FrozenList(("All checks passed",)), 0)
    )


def test_the_policy_reports_each_kind_of_problem_in_order() -> None:
    texts = {
        "exceptions.toml": "[[exception]]\npath = 'x'\n"
        + entry("gone/**", "comment")
        + entry("tool.cfg", "drift:other"),
        "tool.cfg": "weak",
        "a.src": "# allow it\n\n# note\nsplit(',')\n",
    }
    outcome = run(
        Policy(FAKE, STD, FrozenList(texts), ignored=FrozenList(("tool.cfg",))),
        texts,
    )
    differs = (
        "differs; fix: copy the standard's, or, if it can't apply, a"
        " `drift:setting` exception with its reason"
    )
    comment = reshaped(Comment(3, "line", "# note"), "doc")
    record = (
        "[record-format] handwritten delimited file record; fix: use a codec"
        " with a declared record type"
    )
    assert lines(outcome) == (
        (
            "exceptions.toml: exception 1 needs a path, a rule and a reason;"
            " fix: give it a non-empty `path`, `rule` and `reason`"
        ),
        (
            "exceptions.toml (gone/**, comment): path matches no tracked file;"
            " fix: point the path at a tracked file, or remove the entry"
        ),
        "exceptions.toml (tool.cfg, drift:other): matches no drift; fix: remove the entry",
        (
            "a.src:1: `# allow it` silences linter; fix: change the code so"
            " linter passes, or, if the rule can't apply, an exception for that"
            " rule with its reason"
        ),
        f"a.src:3: {comment}",
        f"a.src:4: {record}",
        f"tool.cfg: {differs}",
        (
            "tool.cfg: git ignores this tracked file, which hides it from the"
            " checks; fix: stop ignoring it, or remove it from git"
        ),
        "Found 8 issues",
    )
    assert outcome.status == 1
    assert outcome.findings == (
        Finding("comment", comment, "a.src", 3),
        Finding("record-format", record, "a.src", 4),
        Finding("drift:setting", differs, "tool.cfg"),
    )


def test_exceptions_cover_findings_by_path_and_fail_when_stale() -> None:
    texts = {
        "exceptions.toml": entry("a.src", "comment")
        + entry("b.src", "comment")
        + entry("b.src", "record-format")
        + entry("tool.cfg", "drift:setting"),
        "tool.cfg": "weak",
        "a.src": "# note\n",
        "b.src": "x\n",
    }
    assert checked(texts) == (
        stale("b.src", "comment"),
        stale("b.src", "record-format"),
        "Found 2 issues",
    )


def test_an_exception_for_a_source_that_does_not_parse_is_not_stale() -> None:
    texts = {"exceptions.toml": entry("*.src", "comment"), "a.src": "broken\n"}
    assert checked(texts, files=FrozenList(("a.src", "c.src"))) == (
        "All checks passed",
    )
    assert checked({**texts, "a.src": "x\n"}) == (
        stale("*.src", "comment"),
        "Found 1 issues",
    )


def test_a_leftover_debug_tag_fails_in_a_source_alone() -> None:
    probe = "a1F2"
    tag = f"[DEBUG-{probe}]"
    texts = {"a.src": f"x [DEBUG-123]\ny {tag}\n", "README.md": tag}
    assert checked(texts) == (
        f"a.src:2: leftover debug tag {tag}; fix: remove the temporary instrumentation",
        "Found 1 issues",
    )


def test_a_rule_exception_needs_its_definition() -> None:
    texts = {"exceptions.toml": entry("a.src", "tidy"), "a.src": "x\n"}
    unknown = (
        "exceptions.toml (a.src, tidy): unknown rule for fake; fix: name a"
        " rule the fake checks print, or remove the entry"
    )
    assert checked(texts) == (unknown, "Found 1 issues")
    defined_texts = {**texts, f"{STD}/rules/tidy.yml": "id: tidy\n"}
    assert run(
        Policy(FAKE, STD, FrozenList(("a.src",))), defined_texts
    ).lines == ("All checks passed",)


def test_an_attribute_exception_needs_an_expect_of_its_lint() -> None:
    texts = {
        "exceptions.toml": entry("a.src", "lint::a"),
        "a.src": "expect(lint::a)\n",
    }
    assert checked(texts) == ("All checks passed",)
    assert checked({**texts, "a.src": "x\n"}) == (
        (
            "exceptions.toml (a.src, lint::a): no matching #[expect] attribute;"
            " fix: remove the entry"
        ),
        "Found 1 issues",
    )


def test_asked_holds_the_files_resolved_outputs_and_ignored_paths() -> None:
    files = ("a.src",)
    assert asked(FAKE, STD, files, None, None) == Policy(
        FAKE, STD, FrozenList(files)
    )
    resolved = FrozenOrderedDict({"lint": "/logs/lint.json"})
    taken = Taken(
        "/work",
        "part/",
        "tree",
        FrozenList(),
        FrozenList(),
        FrozenList(("part/a.log", "other/b.log")),
    )
    assert asked(FAKE, STD, files, resolved, taken) == Policy(
        FAKE, STD, FrozenList(files), resolved, FrozenList(("a.log",))
    )


def test_a_snapshot_holds_the_texts_the_policy_reads_and_the_records() -> None:
    files = FrozenList(("a.src",))
    resolved = FrozenOrderedDict({"lint": "/logs/lint.json", "x": "/none"})
    texts = {
        "a.src": "x\n",
        "tool.cfg": "p",
        f"{STD}/tool.cfg": "s",
        "/logs/lint.json": "[]",
    }
    records = FrozenOrderedDict({Wanted(EXCEPTION_DOCUMENT, ""): object()})
    taken = snapshot_of(Policy(FAKE, STD, files, resolved), texts, records)
    assert taken == Snapshot(
        files,
        FrozenOrderedDict({"tool.cfg": "p", "a.src": "x\n"}),
        FrozenOrderedDict({"tool.cfg": "s"}),
        FrozenOrderedDict({"lint": "[]"}),
        records,
    )
    assert taken.records is records


def test_a_finding_s_line_is_split_from_the_last_colon() -> None:
    issue = Issue("c:d/a.src:3", "bad", "rule")
    assert source_path(issue) == "c:d/a.src"
    assert found_in(issue) == Finding("rule", "bad", "c:d/a.src", 3)
    assert found_in(Issue("c:d", "bad", "rule")) == Finding(
        "rule", "bad", "c:d"
    )
