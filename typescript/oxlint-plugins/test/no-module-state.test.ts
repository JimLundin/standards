import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/no-module-state": "error" } as const;
const check = lintCases(rules, { messages: true });
const binding =
  "standards(no-module-state) Mutable module-level binding: use const, or keep it inside a function.";
const collection =
  "standards(no-module-state) Mutable module-level collection: use as const, a readonly type, or keep it inside a function.";

const bindings = `let count = 0;
var total = 0;
export const sum = (): number => count + total;
`;
const collections = `const cache = new Map<string, number>();
const seen = new Set<string>();
const names = ["Ada"];
const counts = { ada: 1 };
export const all = (): number => cache.size + seen.size + names.length + counts.ada;
`;
const local = `export const count = (limit: number): number => {
	let total = 0;
	while (total < limit) total += 1;
	return total;
};
`;
const readonly = `const limit = 3;
const names = ["Ada"] as const;
const counts = { ada: 1 } as const satisfies Record<string, number>;
const seen: ReadonlySet<string> = new Set(["Ada"]);
const cache: ReadonlyMap<string, number> = new Map();
const list: readonly string[] = ["Ada"];
export const all = (): number =>
	limit + names.length + counts.ada + seen.size + cache.size + list.length;
`;

const script = `let exposed = 0;
const cache = new WeakMap();
const seen = new WeakSet();
const letters = new Array<string>();
`;
const declarations = `declare let ambient: number;
declare const external: Map<string, number>;
for (const entry of external) {
  void entry;
}
`;
const readonlyReferences = `export const names: ReadonlyArray<string> = ["Ada"];
export const counts: Readonly<{ ada: number }> = { ada: 1 };
`;
const otherConstructors = `class Map {}
namespace Custom { export class Set {} }
export const local = new Map();
export const qualified = new Custom.Set();
export const date = new Date();
`;
const mutableAnnotations = `namespace Custom { export type ReadonlyArray<T> = T[]; }
export const regular: string[] = ["Ada"];
export const map: Map<string, number> = new Map();
export const qualified: Custom.ReadonlyArray<string> = ["Ada"];
export const keys: keyof Record<string, number> = { ada: 1 } as unknown as string;
`;
const mutableAssertions = `namespace Custom { export type Value = readonly unknown[]; }
export const checked = ["Ada"] satisfies string[];
export const cast = ["Ada"] as string[];
export const hidden = { ada: 1 } as unknown;
export const qualified = [] as Custom.Value;
export const record = { ada: 1 } as Record<string, number>;
`;

describe("no-module-state", () => {
  it.effect(
    "reports a module-level let and var",
    check(bindings, (found) => {
      expect(found).toStrictEqual([`1 ${binding}`, `2 ${binding}`]);
    }),
  );

  it.effect(
    "reports a module-level mutable collection",
    check(collections, (found) => {
      expect(found).toStrictEqual([
        `1 ${collection}`,
        `2 ${collection}`,
        `3 ${collection}`,
        `4 ${collection}`,
      ]);
    }),
  );

  it.effect(
    "doesn't report a let inside a function",
    check(local, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "doesn't report a module-level const of a readonly value",
    check(readonly, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "reports mutable bindings and weak collections in scripts",
    check(script, (found) => {
      expect(found).toStrictEqual([
        `1 ${binding}`,
        `2 ${collection}`,
        `3 ${collection}`,
        `4 ${collection}`,
      ]);
    }),
  );
});

describe("no-module-state annotations and constructors", () => {
  it.effect(
    "accepts ambient declarations and loop bindings without initializers",
    check(declarations, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "accepts readonly arrays and records by their declared types",
    check(readonlyReferences, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "only recognizes collection constructors that refer to built-in identifiers",
    check(otherConstructors, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "reports a mutable value with an annotation that does not make it readonly",
    check(mutableAnnotations, (found) => {
      expect(found).toStrictEqual([
        `2 ${collection}`,
        `3 ${collection}`,
        `4 ${collection}`,
        `5 ${collection}`,
      ]);
    }),
  );

  it.effect(
    "follows assertions that do not make the collection readonly",
    check(mutableAssertions, (found) => {
      expect(found).toStrictEqual([
        `2 ${collection}`,
        `3 ${collection}`,
        `4 ${collection}`,
        `5 ${collection}`,
        `6 ${collection}`,
      ]);
    }),
  );
});
