import { describe, expect, it } from "@effect/vitest";
import standards from "@standards/oxlint-plugins";

describe("rule metadata", () => {
  it.each([
    "no-module-state",
    "no-plain-class",
    "no-throw",
    "no-try",
    "readonly-members",
    "readonly-types",
  ])("publishes a description for %s", (name) => {
    expect.hasAssertions();
    expect(standards.rules[name]?.meta?.docs?.description).toMatch(/\S/u);
  });

  it.each([
    "no-module-state",
    "no-plain-class",
    "no-react-effect-hook",
    "no-throw",
    "no-try",
    "readonly-members",
    "readonly-types",
  ])("classifies %s as a problem", (name) => {
    expect.hasAssertions();
    expect(standards.rules[name]?.meta?.type).toBe("problem");
  });
});
