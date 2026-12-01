import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/readonly-members": "error" } as const;
const check = lintCases(rules, { messages: true });
const finding =
  "standards(readonly-members) Mutable property: mark it readonly and return a new value instead.";

describe("readonly-members", () => {
  it.effect(
    "reports mutable class properties and type members",
    check(
      [
        "export class Counter {",
        "\tcount = 0;",
        "\t#hidden = 1;",
        "\tread(): number { return this.count + this.#hidden; }",
        "}",
        "export interface Point { x: number }",
        "export type Pair = { left: string };",
        "export abstract class Shape {",
        "\tabstract size: number;",
        "}",
        "",
      ].join("\n"),
      (found) => {
        expect(found).toStrictEqual([
          `2 ${finding}`,
          `3 ${finding}`,
          `6 ${finding}`,
          `7 ${finding}`,
          `9 ${finding}`,
        ]);
      },
    ),
  );

  it.effect(
    "doesn't report readonly members",
    check(
      [
        "export class Counter {",
        "\treadonly count = 0;",
        "\tstatic readonly start = 0;",
        "\tread(): number { return this.count; }",
        "}",
        "export interface Point { readonly x: number; read(): number }",
        "export type Pair = { readonly left: string };",
        "export abstract class Shape { abstract readonly size: number; }",
        "",
      ].join("\n"),
      (found) => {
        expect(found).toStrictEqual([]);
      },
    ),
  );
});
