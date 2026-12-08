from pathlib import Path
lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import Case, Found, example_files
from standards_testkit.helpers import STANDARDS
from standards_testkit.recorded import overlaid
from standards_testkit.recordings import recorded

INDEX = "packages/core/src/index.ts"
CASING = "packages/core/src/casing.ts"
LIMITS = "packages/core/src/limits.ts"
PROMISED = "packages/core/src/promised.ts"
MASKED = "packages/core/src/masked.ts"
REACTED = "packages/core/src/reacted.ts"
ROUTE = "packages/shell/src/route.ts"
HEAD = """\
import { Schema } from "effect";

const Greeting = Schema.Struct({ name: Schema.String });

type Greeting = typeof Greeting.Type;

const GreetingJson = Schema.fromJsonString(Greeting);
"""
PROMISE = """\
export const promised = (): Promise<number> => Promise.resolve(1);
"""
DATA = """\
export const doubled = (count: number): number => count + count;
"""
THREE_DECISIONS = """\
export const route = (path: string, verbose: boolean): string => {
\tif (path === "") {
\t\treturn "root";
\t}
\treturn verbose && path.length > 1 ? path : "short";
};
"""
TWO_DECISIONS = """\
export const route = (path: string, verbose: boolean): string => {
\tif (path === "") {
\t\treturn "root";
\t}
\treturn verbose ? path : "short";
};
"""
BITWISE = """\
export const masked = (left: number, right: number): number => left & right;
"""
ADDED = """\
export const masked = (left: number, right: number): number => left + right;
"""
REACT_IMPORT = """\
import { version } from "react";

export const reactVersion: string = version;
"""
EFFECT_IMPORT = """\
import { Schema } from "effect";

export const Name = Schema.String;
"""
LOWER = """\
const lower = (name: string): string => name.toLowerCase();

export { lower };
"""
LOWERED = """\
import { lower } from "./casing.ts";
"""
LOWERED_GREET = """
const greet = (greeting: Greeting): string => `Hello, ${lower(greeting.name)}`;

export { Greeting, GreetingJson, greet };
"""
BOUNDS = """\
const limits = { high: 2, low: 1 };

export { limits };
"""
BOUNDED = """\
import { limits } from "./limits.ts";
"""
LOW_GREET = """
const greet = (greeting: Greeting): string =>
  `Hello, ${greeting.name.slice(limits.low)}`;

export { Greeting, GreetingJson, greet };
"""
BOTH_GREET = """
const greet = (greeting: Greeting): string =>
  `Hello, ${greeting.name.slice(limits.low, limits.high)}`;

export { Greeting, GreetingJson, greet };
"""


RECORDED = Path(__file__).parent / "recorded"
CONFIG = STANDARDS / "packages/typescript/config"
EXAMPLE = CONFIG / "fixtures/compliant"
BASELINE = example_files(EXAMPLE) | FrozenOrderedDict(
    (name, (CONFIG / name).read_text(encoding="utf-8"))
    for name in ("stryker.config.json", "tsconfig.base.json")
)


def laid(case: Case) -> FrozenOrderedDict[str, str]:
    return overlaid(BASELINE, case.files, case.removed)


def case(
    rule: str,
    unit: str,
    files: Mapping[str, str],
    record: str = "",
    *findings: Found,
) -> Case:
    return Case(
        rule,
        unit,
        FrozenOrderedDict(files),
        FrozenList(findings),
        recorded(RECORDED, record),
        record,
    )


CASES = FrozenList((
    case(
        "api",
        "api",
        {PROMISED: PROMISE},
        "api-promise",
        Found("api", PROMISED, 1),
    ),
    case("api", "api", {PROMISED: DATA}, "api-data"),
    case(
        "shell",
        "shell",
        {ROUTE: THREE_DECISIONS},
        "shell-three",
        Found("shell", ROUTE, 1),
    ),
    case("shell", "shell", {ROUTE: TWO_DECISIONS}, "shell-two"),
    case(
        "lint/eslint/no-bitwise",
        "lint",
        {MASKED: BITWISE},
        "bitwise",
        Found("eslint(no-bitwise)", MASKED, 1),
    ),
    case("lint/eslint/no-bitwise", "lint", {MASKED: ADDED}, "added"),
    case(
        "purity:react",
        "lint",
        {REACTED: REACT_IMPORT},
        "react",
        Found("eslint(no-restricted-imports)", REACTED, 1),
    ),
    case("purity:react", "lint", {REACTED: EFFECT_IMPORT}, "effect"),
    case(
        "unused",
        "unused",
        {CASING: LOWER},
        "lower",
        Found("knip/files", CASING),
    ),
    case(
        "unused",
        "unused",
        {CASING: LOWER, INDEX: LOWERED + HEAD + LOWERED_GREET},
        "lowered",
    ),
    case(
        "unused-members:limits.high",
        "unused-members",
        {LIMITS: BOUNDS, INDEX: BOUNDED + HEAD + LOW_GREET},
        "members-low",
        Found("unused-members:limits.high", LIMITS, 1),
    ),
    case(
        "unused-members:limits.high",
        "unused-members",
        {LIMITS: BOUNDS, INDEX: BOUNDED + HEAD + BOTH_GREET},
        "members-both",
    ),
))
