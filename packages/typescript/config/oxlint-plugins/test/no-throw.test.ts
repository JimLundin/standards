import { describe, expect, it } from "@effect/vitest";
import { ruleCases } from "./rule.ts";

const mismatch = ruleCases("no-throw");
const finding =
  "throw: fail with a Data.TaggedError through Effect.fail, so the error is in the Effect's type.";

const thrown = `export const fail = (): never => {
	throw new Error("no");
};
export const rethrow = (reason: unknown): never => {
	throw reason;
};
`;

describe("no-throw", () => {
  it("reports each throw statement", () => {
    expect.hasAssertions();
    expect(
      mismatch(thrown, [
        [2, finding],
        [5, finding],
      ]),
    ).toBe("");
  });
});
