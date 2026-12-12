from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping

from checks.plan.reads import Keying, named
from checks.runtime.holds import Opened, claims_of, keyed, opened
from librarian.core.keys import Part
from librarian.core.tree import File, RepoPath, parse_path
from librarian.shell.interfaces.library import Keys
from standards_testkit.worktrees import tracked_project, write
from std.collections import FrozenList, FrozenOrderedDict

from standards_typescript.languages.typescript import FORMAT, LINT

EXCEPTIONS: Final = """\
[[exception]]
path = "src/a.ts"
rule = "oxlint/eslint/no-console"
reason = "a CLI"

[[exception]]
path = "src/b.ts"
rule = "oxlint/eslint/no-console"
reason = "a CLI"
"""
A_SOURCE: Final = """\
import { h } from "./b";

export function f(): number {
  return h();
}

export function g(): number {
  return 2;
}
"""
B_SOURCE: Final = "export function h(): number {\n  return 3;\n}\n"
SOURCES: Final = FrozenOrderedDict({
    "package.json": '{"name": "p", "type": "module"}\n',
    "tsconfig.json": '{"compilerOptions": {"strict": true}}\n',
    ".oxfmtrc.json": '{"printWidth": 80}\n',
    "oxlint.config.ts": "export default {};\n",
    "exceptions.toml": EXCEPTIONS,
    "src/a.ts": A_SOURCE,
    "src/b.ts": B_SOURCE,
    "README.md": "# p\n",
})
ROOT: Final = Part(path=RepoPath(parts=FrozenList()))


def file_at(keys: Keys, text: str) -> File:
    path = parse_path(text)
    assert isinstance(path, RepoPath)
    found = keys.tree.file(path)
    assert isinstance(found, File)
    return found


def keys_of(keys: Keys, *, keying: Keying) -> FrozenOrderedDict[str, str]:
    files = (file_at(keys, "src/a.ts"), file_at(keys, "src/b.ts"))
    found = keyed(
        claims_of(
            keying,
            check="typescript check",
            library=Opened(keys=keys, part=ROOT),
            files=files,
            pins=FrozenOrderedDict(),
        ),
        keys=keys,
    )
    return FrozenOrderedDict(
        (named(each.unit.subject), each.key) for each in found
    )


def changed(
    before: Mapping[str, str], after: Mapping[str, str]
) -> FrozenList[str]:
    assert before.keys() == after.keys()
    return FrozenList(
        sorted(name for name, old in before.items() if after.get(name) != old)
    )


def edited(root: Path, keys: Keys, *, files: Mapping[str, str]) -> Keys:
    write(root, files=files)
    found = keys.refreshed()
    assert isinstance(found, Keys)
    return found


def opened_keys(root: Path) -> Keys:
    found = opened(tracked_project(root, files=SOURCES), root=root)
    assert isinstance(found, Opened)
    return found.keys


def test_lint_keys_follow_the_symbol_its_file_and_its_exceptions(
    tmp_path: Path,
) -> None:
    first = opened_keys(tmp_path)
    before = keys_of(first, keying=LINT)
    body = edited(
        tmp_path,
        first,
        files=FrozenOrderedDict({
            "src/a.ts": A_SOURCE.replace("return 2", "return 20")
        }),
    )
    after_body = keys_of(body, keying=LINT)
    excepted = edited(
        tmp_path,
        body,
        files=FrozenOrderedDict({
            "exceptions.toml": EXCEPTIONS.replace(
                'reason = "a CLI"\n', 'reason = "a tool"\n', 1
            )
        }),
    )
    after_exception = keys_of(excepted, keying=LINT)
    readme = edited(
        tmp_path, excepted, files=FrozenOrderedDict({"README.md": "# q\n"})
    )

    assert (
        changed(before, after_body),
        changed(after_body, after_exception),
        changed(after_exception, keys_of(readme, keying=LINT)),
    ) == (
        FrozenList(("src/a.ts::g",)),
        FrozenList(("src/a.ts::<toplevel>", "src/a.ts::f", "src/a.ts::g")),
        (),
    )


def test_format_keys_follow_the_file_and_the_formatter_config(
    tmp_path: Path,
) -> None:
    first = opened_keys(tmp_path)
    before = keys_of(first, keying=FORMAT)
    body = edited(
        tmp_path, first, files=FrozenOrderedDict({"src/b.ts": B_SOURCE + "\n"})
    )
    after_body = keys_of(body, keying=FORMAT)
    config = edited(
        tmp_path,
        body,
        files=FrozenOrderedDict({".oxfmtrc.json": '{"printWidth": 100}\n'}),
    )

    assert (
        changed(before, after_body),
        changed(after_body, keys_of(config, keying=FORMAT)),
    ) == (FrozenList(("src/b.ts",)), FrozenList(("src/a.ts", "src/b.ts")))
