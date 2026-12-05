import { Effect } from "effect";
import { expect } from "@effect/vitest";
import type { sharedProject } from "#test/project";

type MeasureCase = ReturnType<typeof sharedProject>;

interface Placed {
  readonly layer: string;
  readonly root: string;
  readonly path: string;
}

const shell = "packages/shell";

const inShell = (path: string): Placed => ({ layer: "shell", path, root: shell });

const measured = (
  project: MeasureCase,
  placed: Placed,
  source: string,
): Effect.Effect<ReadonlyArray<string>, unknown> =>
  Effect.map(project([{ ...placed, source }]), (lines) =>
    lines
      .filter((line) => line.startsWith('{"entry"'))
      .map((line) => line.replace(/,"start":\d+/u, "")),
  );

type Entered = readonly [string, number, boolean?];

const entriesOf =
  (project: MeasureCase) =>
  (placed: Placed, source: string, entered: ReadonlyArray<Entered>): Effect.Effect<void, unknown> =>
    Effect.map(measured(project, placed, source), (lines) => {
      expect(lines).toStrictEqual(
        entered.map(([entry, line, provider]) =>
          JSON.stringify({
            entry,
            layer: placed.layer,
            line,
            path: placed.path,
            provider,
            root: placed.root,
          }),
        ),
      );
    });

const inUi: Readonly<Placed> = {
  layer: "ui",
  path: "packages/ui/src/main.tsx",
  root: "packages/ui",
};

export { entriesOf, inShell, inUi, shell };
