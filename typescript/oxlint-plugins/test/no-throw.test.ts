import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/no-throw": "error" } as const;
const check = lintCases(rules, { messages: true });
const finding =
  "standards(no-throw) throw: fail with a Data.TaggedError through Effect.fail, so the error is in the Effect's type.";

const thrown = `export const fail = (): never => {
	throw new Error("no");
};
export const rethrow = (reason: unknown): never => {
	throw reason;
};
`;

describe("no-throw", () => {
  it.effect(
    "reports each throw statement",
    check(thrown, (found) => {
      expect(found).toStrictEqual([`2 ${finding}`, `5 ${finding}`]);
    }),
  );
});
