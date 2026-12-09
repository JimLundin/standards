from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import example_files
from standards_testkit.catalogued import Case, Found
from standards_testkit.helpers import STANDARDS
from standards_testkit.recorded import overlaid
from standards_testkit.recordings import recorded

INDEX: Final = "packages/core/src/index.ts"
CASING: Final = "packages/core/src/casing.ts"
LIMITS: Final = "packages/core/src/limits.ts"
PROMISED: Final = "packages/core/src/promised.ts"
MASKED: Final = "packages/core/src/masked.ts"
REACTED: Final = "packages/core/src/reacted.ts"
ROUTE: Final = "packages/shell/src/route.ts"
BANNER: Final = "packages/core/src/banner.tsx"
HEAD: Final = """\
import { Schema } from "effect";

const Greeting = Schema.Struct({ name: Schema.String });

type Greeting = typeof Greeting.Type;

const GreetingJson = Schema.fromJsonString(Greeting);
"""
PROMISE: Final = """\
export const promised = (): Promise<number> => Promise.resolve(1);
"""
DATA: Final = """\
export const doubled = (count: number): number => count + count;
"""
THREE_DECISIONS: Final = """\
export const route = (path: string, verbose: boolean): string => {
\tif (path === "") {
\t\treturn "root";
\t}
\treturn verbose && path.length > 1 ? path : "short";
};
"""
TWO_DECISIONS: Final = """\
export const route = (path: string, verbose: boolean): string => {
\tif (path === "") {
\t\treturn "root";
\t}
\treturn verbose ? path : "short";
};
"""
BITWISE: Final = """\
export const masked = (left: number, right: number): number => left & right;
"""
ADDED: Final = """\
export const masked = (left: number, right: number): number => left + right;
"""
REACT_IMPORT: Final = """\
import { version } from "react";

export const reactVersion: string = version;
"""
EFFECT_IMPORT: Final = """\
import { Schema } from "effect";

export const Name = Schema.String;
"""
LOWER: Final = """\
const lower = (name: string): string => name.toLowerCase();

export { lower };
"""
LOWERED: Final = """\
import { lower } from "./casing.ts";
"""
LOWERED_GREET: Final = """
const greet = (greeting: Greeting): string => `Hello, ${lower(greeting.name)}`;

export { Greeting, GreetingJson, greet };
"""
BOUNDS: Final = """\
const limits = { high: 2, low: 1 };

export { limits };
"""
BOUNDED: Final = """\
import { limits } from "./limits.ts";
"""
LOW_GREET: Final = """
const greet = (greeting: Greeting): string =>
  `Hello, ${greeting.name.slice(limits.low)}`;

export { Greeting, GreetingJson, greet };
"""
BOTH_GREET: Final = """
const greet = (greeting: Greeting): string =>
  `Hello, ${greeting.name.slice(limits.low, limits.high)}`;

export { Greeting, GreetingJson, greet };
"""

UNTYPED_BANNER: Final = """\
import { Schema } from "effect";

export const Title = Schema.Any;

export const Banner = () => <h1>Hello</h1>;
"""
TYPED_BANNER: Final = """\
import { Schema } from "effect";

export const Title = Schema.String;

export const Banner = () => <h1>Hello</h1>;
"""

STATE: Final = "packages/core/src/state.ts"
THROWN: Final = """\
export const thrown = (reason: string): never => {
\tthrow new Error(reason);
};
"""
FAILED: Final = """\
import { Data, Effect } from "effect";

export class Failed extends Data.TaggedError("Failed")<{
\treadonly reason: string;
}> {}

export const failed = (reason: string): Effect.Effect<never, Failed> =>
\tEffect.fail(new Failed({ reason }));
"""
TRIED: Final = """\
export const tried = (run: () => string, fallback: string): string => {
\ttry {
\t\treturn run();
\t} catch {
\t\treturn fallback;
\t}
};
"""
CAUGHT: Final = """\
import { Effect } from "effect";

export const caught = (run: () => string): Effect.Effect<string> =>
\tEffect.try({ catch: () => "failed", try: run }).pipe(
\t\tEffect.catch(() => Effect.succeed("fallback")),
\t);
"""
COUNTER: Final = """\
let count = 0;

export const bump = (): number => count + 1;
"""
CONSTANT: Final = """\
const count = 0;

export const bump = (): number => count + 1;
"""
NAMES: Final = """\
export const names = ["Ada"];
"""
CONSTANT_NAMES: Final = """\
export const names = ["Ada"] as const;
"""
LISTED: Final = """\
export const first = (names: string[]): string | undefined => names[0];
"""
READONLY_LISTED: Final = """\
export const first = (names: readonly string[]): string | undefined => names[0];
"""
COUNTED: Final = """\
export interface Counted {
\tcount: number;
}
"""
READONLY_COUNTED: Final = """\
export interface Counted {
\treadonly count: number;
}
"""
PLAIN: Final = "export class Greeter {}\n"
PARSED: Final = (
    "export const parsed = (text: string): unknown => JSON.parse(text);\n"
)
DECODED: Final = """\
import { Schema } from "effect";

export const decoded = Schema.decodeUnknownSync(Schema.fromJsonString(Schema.String));
"""
RESPONDED: Final = (
    "export const read = (response: Response) => response.json();\n"
)
TEXTED: Final = "export const read = (response: Response) => response.text();\n"
HOOKED: Final = (
    'import React from "react";\n\nexport const hook = React.useEffect;\n'
)
FRAGMENT: Final = (
    'import React from "react";\n\nexport const fragment = React.Fragment;\n'
)
LOADED: Final = 'import { load } from "js-yaml";\n\nexport { load };\n'
DUMPED: Final = 'import { dump } from "js-yaml";\n\nexport { dump };\n'


RECORDED: Final = Path(__file__).parent / "recorded"
SCANS: Final = FrozenList(("ast-grep-0.jsonl", "ast-grep-1.jsonl"))
CONFIG: Final = STANDARDS / "packages/typescript/config"
EXAMPLE: Final = CONFIG / "fixtures/compliant"
BASELINE: Final = example_files(EXAMPLE) | FrozenOrderedDict(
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


CASES: Final = FrozenList((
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
        "schema-any",
        "rules",
        {BANNER: UNTYPED_BANNER},
        "schema-any",
        Found("schema-any", BANNER, 3),
    ),
    case("schema-any", "rules", {BANNER: TYPED_BANNER}, "typed-banner"),
    case("throw", "rules", {STATE: THROWN}, "throw", Found("throw", STATE, 2)),
    case("throw", "rules", {STATE: FAILED}, "failed"),
    case(
        "try-catch",
        "rules",
        {STATE: TRIED},
        "try-catch",
        Found("try-catch", STATE, 2),
    ),
    case("try-catch", "rules", {STATE: CAUGHT}, "caught"),
    case(
        "module-binding",
        "rules",
        {STATE: COUNTER},
        "module-binding",
        Found("module-binding", STATE, 1),
    ),
    case("module-binding", "rules", {STATE: CONSTANT}, "constant"),
    case(
        "module-collection",
        "rules",
        {STATE: NAMES},
        "module-collection",
        Found("module-collection", STATE, 1),
    ),
    case(
        "module-collection", "rules", {STATE: CONSTANT_NAMES}, "constant-names"
    ),
    case(
        "readonly-types",
        "rules",
        {STATE: LISTED},
        "readonly-types",
        Found("readonly-types", STATE, 1),
    ),
    case(
        "readonly-types", "rules", {STATE: READONLY_LISTED}, "readonly-listed"
    ),
    case(
        "readonly-members",
        "rules",
        {STATE: COUNTED},
        "readonly-members",
        Found("readonly-members", STATE, 2),
    ),
    case(
        "readonly-members",
        "rules",
        {STATE: READONLY_COUNTED},
        "readonly-counted",
    ),
    case(
        "plain-class",
        "rules",
        {STATE: PLAIN},
        "plain-class",
        Found("plain-class", STATE, 1),
    ),
    case("plain-class", "rules", {STATE: FAILED}, "tagged-class"),
    case(
        "json-parse",
        "rules",
        {STATE: PARSED},
        "json-parse",
        Found("json-parse", STATE, 1),
    ),
    case("json-parse", "rules", {STATE: DECODED}, "decoded-json"),
    case(
        "response-json",
        "rules",
        {STATE: RESPONDED},
        "response-json",
        Found("response-json", STATE, 1),
    ),
    case("response-json", "rules", {STATE: TEXTED}, "response-text"),
    case(
        "react-effect-hook",
        "rules",
        {STATE: HOOKED},
        "react-effect-hook",
        Found("react-effect-hook", STATE, 3),
    ),
    case("react-effect-hook", "rules", {STATE: FRAGMENT}, "react-fragment"),
    case(
        "untyped-parser",
        "rules",
        {STATE: LOADED},
        "untyped-parser",
        Found("untyped-parser", STATE, 1),
    ),
    case("untyped-parser", "rules", {STATE: DUMPED}, "yaml-dump"),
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
