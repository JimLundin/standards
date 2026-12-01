import { describe, expect, it } from "vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/no-throw": "error" } as const;
const check = lintCases(rules);

const thrown = `export const fail = (): never => {
	throw new Error("no");
};
export const rethrow = (reason: unknown): never => {
	throw reason;
};
`;

describe("no-throw", () => {
  it(
    "reports each throw statement",
    check(thrown, (found) => {
      expect(found).toStrictEqual(["2 standards(no-throw)", "5 standards(no-throw)"]);
    }),
  );
});
