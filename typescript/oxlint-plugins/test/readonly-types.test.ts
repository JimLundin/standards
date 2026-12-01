import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/readonly-types": "error" } as const;
const check = lintCases(rules, { messages: true });
const finding =
  "standards(readonly-types) Mutable collection type: use readonly T[], ReadonlyArray, ReadonlyMap or ReadonlySet.";

describe("readonly-types", () => {
  it.effect(
    "reports mutable array and collection types",
    check(
      [
        "export type Names = string[];",
        "export type Counts = Array<number>;",
        "export type Index = Map<string, number>;",
        "export type Seen = Set<string>;",
        "export type Grid = readonly number[][];",
        "export type NameKey = keyof string[];",
        "export type Parents = WeakMap<object, object>;",
        "export type Visited = WeakSet<object>;",
        "",
      ].join("\n"),
      (found) => {
        expect(found).toStrictEqual([
          `1 ${finding}`,
          `2 ${finding}`,
          `3 ${finding}`,
          `4 ${finding}`,
          `5 ${finding}`,
          `6 ${finding}`,
          `7 ${finding}`,
          `8 ${finding}`,
        ]);
      },
    ),
  );

  it.effect(
    "allows readonly types and qualified names",
    check(
      [
        "export type Names = readonly string[];",
        "export type Counts = ReadonlyArray<number>;",
        "export type Index = ReadonlyMap<string, number>;",
        "export type Seen = ReadonlySet<string>;",
        "export type Grid = readonly (readonly number[])[];",
        "declare namespace Model { export type Set<T> = { readonly value: T }; }",
        "export type Value = Model.Set<number>;",
        "",
      ].join("\n"),
      (found) => {
        expect(found).toStrictEqual([]);
      },
    ),
  );
});
