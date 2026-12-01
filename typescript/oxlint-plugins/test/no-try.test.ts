import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/no-try": "error" } as const;
const check = lintCases(rules, { messages: true });
const finding =
  "standards(no-try) try/catch: handle an Effect's typed errors with Effect.catchTag, Effect.ensuring or Effect.acquireRelease, and wrap code that throws in Effect.try.";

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
      expect(found).toStrictEqual([`2 ${finding}`, `9 ${finding}`]);
    }),
  );
});
