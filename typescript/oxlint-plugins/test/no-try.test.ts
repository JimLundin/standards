import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/no-try": "error" } as const;
const check = lintCases(rules);

const tried = `export const guarded = (run: () => number): number => {
	try {
		return run();
	} catch {
		return 0;
	}
};
export const cleaned = (run: () => number, done: () => void): number => {
	try {
		return run();
	} finally {
		done();
	}
};
`;

describe("no-try", () => {
  it.effect(
    "reports each try statement, with a catch or a finally",
    check(tried, (found) => {
      expect(found).toStrictEqual(["2 standards(no-try)", "9 standards(no-try)"]);
    }),
  );
});
