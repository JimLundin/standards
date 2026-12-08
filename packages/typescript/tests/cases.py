lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.catalogued import Case, Found

INDEX = "packages/core/src/index.ts"
CASING = "packages/core/src/casing.ts"
LIMITS = "packages/core/src/limits.ts"
PROMISED = "packages/core/src/promised.ts"
MASKED = "packages/core/src/masked.ts"
REACTED = "packages/core/src/reacted.ts"
ROUTE = "packages/shell/src/route.ts"
BANNER = "packages/core/src/banner.tsx"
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

UNTYPED_BANNER = """\
import { Schema } from "effect";

export const Title = Schema.Any;

export const Banner = () => <h1>Hello</h1>;
"""
TYPED_BANNER = """\
import { Schema } from "effect";

export const Title = Schema.String;

export const Banner = () => <h1>Hello</h1>;
"""

STATE = "packages/core/src/state.ts"
THROWN = """\
export const thrown = (reason: string): never => {
\tthrow new Error(reason);
};
"""
FAILED = """\
import { Data, Effect } from "effect";

export class Failed extends Data.TaggedError("Failed")<{
\treadonly reason: string;
}> {}

export const failed = (reason: string): Effect.Effect<never, Failed> =>
\tEffect.fail(new Failed({ reason }));
"""
TRIED = """\
export const tried = (run: () => string, fallback: string): string => {
\ttry {
\t\treturn run();
\t} catch {
\t\treturn fallback;
\t}
};
"""
CAUGHT = """\
import { Effect } from "effect";

export const caught = (run: () => string): Effect.Effect<string> =>
\tEffect.try({ catch: () => "failed", try: run }).pipe(
\t\tEffect.catch(() => Effect.succeed("fallback")),
\t);
"""
COUNTER = """\
let count = 0;

export const bump = (): number => count + 1;
"""
CONSTANT = """\
const count = 0;

export const bump = (): number => count + 1;
"""
NAMES = """\
export const names = ["Ada"];
"""
CONSTANT_NAMES = """\
export const names = ["Ada"] as const;
"""
LISTED = """\
export const first = (names: string[]): string | undefined => names[0];
"""
READONLY_LISTED = """\
export const first = (names: readonly string[]): string | undefined => names[0];
"""
COUNTED = """\
export interface Counted {
\tcount: number;
}
"""
READONLY_COUNTED = """\
export interface Counted {
\treadonly count: number;
}
"""
PLAIN = "export class Greeter {}\n"
PARSED = "export const parsed = (text: string): unknown => JSON.parse(text);\n"
DECODED = """\
import { Schema } from "effect";

export const decoded = Schema.decodeUnknownSync(Schema.fromJsonString(Schema.String));
"""
RESPONDED = "export const read = (response: Response) => response.json();\n"
TEXTED = "export const read = (response: Response) => response.text();\n"
HOOKED = 'import React from "react";\n\nexport const hook = React.useEffect;\n'
FRAGMENT = (
    'import React from "react";\n\nexport const fragment = React.Fragment;\n'
)
LOADED = 'import { load } from "js-yaml";\n\nexport { load };\n'
DUMPED = 'import { dump } from "js-yaml";\n\nexport { dump };\n'


def case(
    rule: str,
    unit: str,
    files: Mapping[str, str],
    *findings: Found,
    tier: str = "commit",
) -> Case:
    return Case(
        rule, unit, FrozenOrderedDict(files), FrozenList(findings), tier
    )


CASES = FrozenList((
    case("api", "api", {PROMISED: PROMISE}, Found("api", PROMISED, 1)),
    case("api", "api", {PROMISED: DATA}),
    case("shell", "shell", {ROUTE: THREE_DECISIONS}, Found("shell", ROUTE, 1)),
    case("shell", "shell", {ROUTE: TWO_DECISIONS}),
    case(
        "lint/eslint/no-bitwise",
        "lint",
        {MASKED: BITWISE},
        Found("eslint(no-bitwise)", MASKED, 1),
    ),
    case("lint/eslint/no-bitwise", "lint", {MASKED: ADDED}),
    case(
        "purity:react",
        "lint",
        {REACTED: REACT_IMPORT},
        Found("eslint(no-restricted-imports)", REACTED, 1),
    ),
    case("purity:react", "lint", {REACTED: EFFECT_IMPORT}),
    case(
        "slop:schema-any",
        "slop",
        {BANNER: UNTYPED_BANNER},
        Found("slop:schema-any", BANNER, 3),
    ),
    case("slop:schema-any", "slop", {BANNER: TYPED_BANNER}),
    case("slop:throw", "slop", {STATE: THROWN}, Found("slop:throw", STATE, 2)),
    case("slop:throw", "slop", {STATE: FAILED}),
    case(
        "slop:try-catch",
        "slop",
        {STATE: TRIED},
        Found("slop:try-catch", STATE, 2),
    ),
    case("slop:try-catch", "slop", {STATE: CAUGHT}),
    case(
        "slop:module-binding",
        "slop",
        {STATE: COUNTER},
        Found("slop:module-binding", STATE, 1),
    ),
    case("slop:module-binding", "slop", {STATE: CONSTANT}),
    case(
        "slop:module-collection",
        "slop",
        {STATE: NAMES},
        Found("slop:module-collection", STATE, 1),
    ),
    case("slop:module-collection", "slop", {STATE: CONSTANT_NAMES}),
    case(
        "slop:readonly-types",
        "slop",
        {STATE: LISTED},
        Found("slop:readonly-types", STATE, 1),
    ),
    case("slop:readonly-types", "slop", {STATE: READONLY_LISTED}),
    case(
        "slop:readonly-members",
        "slop",
        {STATE: COUNTED},
        Found("slop:readonly-members", STATE, 2),
    ),
    case("slop:readonly-members", "slop", {STATE: READONLY_COUNTED}),
    case(
        "slop:plain-class",
        "slop",
        {STATE: PLAIN},
        Found("slop:plain-class", STATE, 1),
    ),
    case("slop:plain-class", "slop", {STATE: FAILED}),
    case(
        "slop:json-parse",
        "slop",
        {STATE: PARSED},
        Found("slop:json-parse", STATE, 1),
    ),
    case("slop:json-parse", "slop", {STATE: DECODED}),
    case(
        "slop:response-json",
        "slop",
        {STATE: RESPONDED},
        Found("slop:response-json", STATE, 1),
    ),
    case("slop:response-json", "slop", {STATE: TEXTED}),
    case(
        "slop:react-effect-hook",
        "slop",
        {STATE: HOOKED},
        Found("slop:react-effect-hook", STATE, 3),
    ),
    case("slop:react-effect-hook", "slop", {STATE: FRAGMENT}),
    case(
        "slop:untyped-parser",
        "slop",
        {STATE: LOADED},
        Found("slop:untyped-parser", STATE, 1),
    ),
    case("slop:untyped-parser", "slop", {STATE: DUMPED}),
    case("unused", "unused", {CASING: LOWER}, Found("knip/files", CASING)),
    case(
        "unused",
        "unused",
        {CASING: LOWER, INDEX: LOWERED + HEAD + LOWERED_GREET},
    ),
    case(
        "unused-members:limits.high",
        "unused-members",
        {LIMITS: BOUNDS, INDEX: BOUNDED + HEAD + LOW_GREET},
        Found("unused-members:limits.high", LIMITS, 1),
        tier="release",
    ),
    case(
        "unused-members:limits.high",
        "unused-members",
        {LIMITS: BOUNDS, INDEX: BOUNDED + HEAD + BOTH_GREET},
        tier="release",
    ),
))
