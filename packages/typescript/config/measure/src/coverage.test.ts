import { Effect, Option } from "effect";
import { covers, only, outsideProgram } from "@standards/measure-core";
import { describe, expect, it } from "@effect/vitest";

const APP = "src/app.ts";
const TEST = "src/app.test.ts";
const LIBRARY = "lib.d.ts";
const LOCAL = { path: APP, standard: false } as const;
const STANDARD = { path: LIBRARY, standard: true } as const;

describe("compiler input coverage", () => {
  it.effect("takes a configured project only when the snapshot has one project", () =>
    Effect.sync(() => {
      expect(only([])).toStrictEqual(Option.none());
      expect(only([APP])).toStrictEqual(Option.some(APP));
      expect(only([APP, TEST])).toStrictEqual(Option.none());
    }),
  );

  it.effect("requires each measured target to be in the program", () =>
    Effect.sync(() => {
      expect(covers([APP, LIBRARY], [APP])).toBe(true);
      expect(covers([APP, LIBRARY], [APP, TEST])).toBe(false);
    }),
  );

  it.effect("accepts a test outside a program made up of listed files and compiler libraries", () =>
    Effect.sync(() => {
      expect(outsideProgram([LOCAL, STANDARD], [TEST], [APP, TEST])).toBe(true);
    }),
  );

  it.effect("refuses a test in the program, a missing test, and an unlisted input", () =>
    Effect.sync(() => {
      expect(outsideProgram([LOCAL, STANDARD], [APP], [APP])).toBe(false);
      expect(outsideProgram([LOCAL, STANDARD], [], [APP])).toBe(false);
      expect(outsideProgram([LOCAL, STANDARD], [TEST], [TEST])).toBe(false);
    }),
  );
});
