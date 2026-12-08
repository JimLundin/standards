from pathlib import Path
lazy from collections.abc import Mapping

from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import recording
from standards_testkit.catalogued import Case, Found, Recorded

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


RECORDED = Path(__file__).parent / "recorded"


def measured(name: str) -> Mapping[str, Recorded]:
    return {"typescript-measure": recording(RECORDED / f"{name}.measure.jsonl")}


def oxlinted(name: str, *, main: int, imports: int) -> Mapping[str, Recorded]:
    return {
        "oxlint": recording(RECORDED / f"{name}.oxlint.json", main),
        "oxlint-imports": recording(
            RECORDED / f"{name}.oxlint-imports.json", imports
        ),
    }


def scanned(name: str) -> Mapping[str, Recorded]:
    return {"ast-grep": recording(RECORDED / f"{name}.ast-grep.jsonl")}


NOTHING = Recorded("")


def knipped(name: str, status: int) -> Mapping[str, Recorded]:
    return {"knip": recording(RECORDED / f"{name}.knip.json", status)}


def case(
    rule: str,
    unit: str,
    files: Mapping[str, str],
    recorded: Mapping[str, Recorded],
    *findings: Found,
) -> Case:
    return Case(
        rule,
        unit,
        FrozenOrderedDict(files),
        FrozenList(findings),
        FrozenOrderedDict(recorded),
    )


CASES = FrozenList((
    case(
        "api",
        "api",
        {PROMISED: PROMISE},
        measured("api-promise"),
        Found("api", PROMISED, 1),
    ),
    case("api", "api", {PROMISED: DATA}, measured("api-data")),
    case(
        "shell",
        "shell",
        {ROUTE: THREE_DECISIONS},
        measured("shell-three"),
        Found("shell", ROUTE, 1),
    ),
    case("shell", "shell", {ROUTE: TWO_DECISIONS}, measured("shell-two")),
    case(
        "lint/eslint/no-bitwise",
        "lint",
        {MASKED: BITWISE},
        oxlinted("bitwise", main=1, imports=0),
        Found("eslint(no-bitwise)", MASKED, 1),
    ),
    case(
        "lint/eslint/no-bitwise",
        "lint",
        {MASKED: ADDED},
        oxlinted("added", main=0, imports=0),
    ),
    case(
        "purity:react",
        "lint",
        {REACTED: REACT_IMPORT},
        oxlinted("react", main=0, imports=1),
        Found("eslint(no-restricted-imports)", REACTED, 1),
    ),
    case(
        "purity:react",
        "lint",
        {REACTED: EFFECT_IMPORT},
        oxlinted("effect", main=0, imports=0),
    ),
    case(
        "slop:schema-any",
        "slop",
        {BANNER: UNTYPED_BANNER},
        scanned("schema-any"),
        Found("slop:schema-any", BANNER, 3),
    ),
    case(
        "slop:schema-any", "slop", {BANNER: TYPED_BANNER}, {"ast-grep": NOTHING}
    ),
    case(
        "slop:throw",
        "slop",
        {STATE: THROWN},
        scanned("throw"),
        Found("slop:throw", STATE, 2),
    ),
    case("slop:throw", "slop", {STATE: FAILED}, {"ast-grep": NOTHING}),
    case(
        "slop:try-catch",
        "slop",
        {STATE: TRIED},
        scanned("try-catch"),
        Found("slop:try-catch", STATE, 2),
    ),
    case("slop:try-catch", "slop", {STATE: CAUGHT}, {"ast-grep": NOTHING}),
    case(
        "slop:module-binding",
        "slop",
        {STATE: COUNTER},
        scanned("module-binding"),
        Found("slop:module-binding", STATE, 1),
    ),
    case(
        "slop:module-binding", "slop", {STATE: CONSTANT}, {"ast-grep": NOTHING}
    ),
    case(
        "slop:module-collection",
        "slop",
        {STATE: NAMES},
        scanned("module-collection"),
        Found("slop:module-collection", STATE, 1),
    ),
    case(
        "slop:module-collection",
        "slop",
        {STATE: CONSTANT_NAMES},
        {"ast-grep": NOTHING},
    ),
    case(
        "slop:readonly-types",
        "slop",
        {STATE: LISTED},
        scanned("readonly-types"),
        Found("slop:readonly-types", STATE, 1),
    ),
    case(
        "slop:readonly-types",
        "slop",
        {STATE: READONLY_LISTED},
        {"ast-grep": NOTHING},
    ),
    case(
        "slop:readonly-members",
        "slop",
        {STATE: COUNTED},
        scanned("readonly-members"),
        Found("slop:readonly-members", STATE, 2),
    ),
    case(
        "slop:readonly-members",
        "slop",
        {STATE: READONLY_COUNTED},
        {"ast-grep": NOTHING},
    ),
    case(
        "unused",
        "unused",
        {CASING: LOWER},
        knipped("lower", 1),
        Found("knip/files", CASING),
    ),
    case(
        "unused",
        "unused",
        {CASING: LOWER, INDEX: LOWERED + HEAD + LOWERED_GREET},
        knipped("lowered", 0),
    ),
    case(
        "unused-members:limits.high",
        "unused-members",
        {LIMITS: BOUNDS, INDEX: BOUNDED + HEAD + LOW_GREET},
        measured("members-low"),
        Found("unused-members:limits.high", LIMITS, 1),
    ),
    case(
        "unused-members:limits.high",
        "unused-members",
        {LIMITS: BOUNDS, INDEX: BOUNDED + HEAD + BOTH_GREET},
        measured("members-both"),
    ),
))
