import { describe, expect, it } from "@effect/vitest";
import { ruleCases } from "./rule.ts";

const mismatch = ruleCases("no-react-effect-hook");
const finding = "Run this effect in an atom of effect/reactivity.";

describe("no-react-effect-hook", () => {
  it("reports member access on default, namespace and aliased default React imports", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        `import React from "react";
import * as ReactNamespace from "react";
import { default as ReactAlias, "default" as ReactStringAlias } from "react";
React.useEffect(() => {});
ReactNamespace.useLayoutEffect(() => {});
const effect = ReactAlias["useEffect"];
function nested() { return ReactStringAlias["useLayoutEffect"]; }
`,
        [4, 5, 6, 7].map((line) => [line, finding] as const),
      ),
    ).toBe("");
  });
});

describe("no-react-effect-hook allowed access", () => {
  it("allows other members, variable keys and nonidentifier receivers", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        `import React from "react";
const useEffect = "useState";
React.useState;
React[useEffect];
React[0];
React[true];
({ React }).React.useEffect;
class Container {
  #useEffect = () => {};
  read() { return React.#useEffect; }
}
`,
        [],
      ),
    ).toBe("");
  });

  it("allows unrelated bindings, shadowed imports and type-only imports", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        `import React from "react";
import OtherReact from "other-react";
import Mixed, { useState as Named } from "react";
import type TypeReact from "react";
import { type default as TypeAlias } from "react";
OtherReact.useEffect;
Named.useEffect;
TypeReact.useEffect;
TypeAlias.useEffect;
Unknown.useEffect;
const LocalReact = { useEffect: () => {} };
LocalReact.useEffect;
function shadowed(React: { useEffect: () => void }) { React.useEffect(); }
`,
        [],
      ),
    ).toBe("");
  });
});
