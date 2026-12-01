import { apiRecords, keepFields } from "@standards/measure-core";
import { describe, expect, it } from "@effect/vitest";
import { Effect } from "effect";

const placement = { layer: "core", path: "api.ts", root: "." } as const;

describe("exported type graphs", () => {
  it.effect("inspects fields only when a class has no method to report", () =>
    Effect.sync(() => {
      expect(keepFields(["work"], [])).toStrictEqual(["work"]);
      expect(keepFields(["work"], ["run"])).toStrictEqual([]);
    }),
  );

  it.effect("skips missing shapes and reports the root signature reached as a callback", () =>
    Effect.sync(() => {
      const signature = { kind: "function", parts: [1, 2], text: "() => Self" } as const;
      const records = apiRecords(placement, {
        line: 1,
        name: "Self",
        nested: { 1: signature },
        roots: [1],
        top: { 1: signature },
      });
      expect(records).toStrictEqual([
        JSON.stringify({
          api: "reaches a function type, `() => Self`",
          export: "Self",
          layer: placement.layer,
          line: 1,
          path: placement.path,
          root: placement.root,
        }),
      ]);
    }),
  );
});
