import { describe, expect, it } from "@effect/vitest";
import { ruleCases } from "./rule.ts";

const mismatch = ruleCases("no-try");
const finding =
  "try/catch: handle an Effect's typed errors with Effect.catchTag, Effect.ensuring or Effect.acquireRelease, and wrap code that throws in Effect.try.";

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
  it("reports each try statement, with a catch or a finally", () => {
    expect.hasAssertions();
    expect(
      mismatch(tried, [
        [2, finding],
        [9, finding],
      ]),
    ).toBe("");
  });
});
