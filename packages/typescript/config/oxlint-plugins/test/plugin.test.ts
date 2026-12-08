import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";
import standards from "@standards/oxlint-plugins";

const check = lintCases(
  Object.fromEntries(Object.keys(standards.rules).map((name) => [`standards/${name}`, "error"])),
);
const failing = `export class Greeter {}
export const parsed = (text: string): unknown => JSON.parse(text);
`;

describe("the plugin in Oxlint", () => {
  it.effect(
    "loads every rule and reports findings under the plugin's name",
    check(failing, (found) => {
      expect(found).toStrictEqual(["1 standards(no-plain-class)", "2 standards(no-untyped-json)"]);
    }),
  );
});

describe("rule metadata", () => {
  it("publishes a description for no-plain-class", () => {
    expect.hasAssertions();
    expect(standards.rules["no-plain-class"]?.meta?.docs?.description).toMatch(/\S/u);
  });

  it.each(["no-plain-class", "no-react-effect-hook"])("classifies %s as a problem", (name) => {
    expect.hasAssertions();
    expect(standards.rules[name]?.meta?.type).toBe("problem");
  });
});
