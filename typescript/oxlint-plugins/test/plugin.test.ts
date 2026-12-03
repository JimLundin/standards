import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";
import standards from "@standards/oxlint-plugins";

const check = lintCases(
  Object.fromEntries(Object.keys(standards.rules).map((name) => [`standards/${name}`, "error"])),
);
const failing = `export const fail = (): never => {
	try {
		throw new Error("no");
	} finally {
		void 0;
	}
};
`;

describe("the plugin in Oxlint", () => {
  it.effect(
    "loads every rule and reports findings under the plugin's name",
    check(failing, (found) => {
      expect(found).toStrictEqual(["2 standards(no-try)", "3 standards(no-throw)"]);
    }),
  );
});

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
