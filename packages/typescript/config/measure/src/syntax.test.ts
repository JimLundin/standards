import { describe, expect, it } from "@effect/vitest";
import { syntaxNode } from "@standards/measure-core";

describe(syntaxNode, () => {
  it("distinguishes a known kind from syntax with no Measure classification", () => {
    expect.assertions(2);
    const location = { imported: false, line: 2, name: "", start: 0 };
    expect(syntaxNode("loop", [], location)).toStrictEqual({
      ...location,
      children: [],
      kind: "loop",
    });
    expect(syntaxNode(undefined, [], location)).toStrictEqual({
      ...location,
      children: [],
      kind: "other",
    });
  });
});
