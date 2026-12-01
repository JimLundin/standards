import { describe, expect, it } from "@effect/vitest";
import { Effect } from "effect";
import { sharedProject } from "#test/project";

const project = sharedProject();

interface Placed {
  readonly layer: string;
  readonly root: string;
  readonly path: string;
}

const shell = "packages/shell";

const inShell = (path: string): Placed => ({ layer: "shell", path, root: shell });

const measured = (placed: Placed, source: string): Effect.Effect<ReadonlyArray<string>, unknown> =>
  Effect.map(project([{ ...placed, source }]), (lines) =>
    lines
      .filter((line) => line.startsWith('{"entry"'))
      .map((line) => line.replace(/,"start":\d+/u, "")),
  );

type Entered = readonly [string, number, boolean?];

const entries = (
  placed: Placed,
  source: string,
  entered: ReadonlyArray<Entered>,
): Effect.Effect<void, unknown> =>
  Effect.map(measured(placed, source), (lines) => {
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

const runtimes = `import { NodeRuntime } from "@effect/platform-node";
import { runMain as run } from "@effect/platform-node/NodeRuntime";
import * as Runtime from "@effect/platform-node/NodeRuntime";
import { Effect } from "effect";
NodeRuntime.runMain(Effect.void);
run(Effect.void);
Runtime?.runMain(Effect.void);
`;

const roots = `import * as Client from "react-dom/client";
import Dom from "react-dom/client";
import { createRoot } from "react-dom/client";
import { RegistryProvider as Provider } from "@effect/atom-react";
createRoot(document.body).render(<Provider />);
export const mount = (element: HTMLElement): void => {
  const root = Client.createRoot(element);
  root.render(<Provider />);
  Dom.createRoot(element).render(<main />);
  const unused = createRoot;
};
`;

const pointFree = `import { NodeRuntime } from "@effect/platform-node";
import { runMain as run } from "@effect/platform-node/NodeRuntime";
import { Effect } from "effect";
Effect.void.pipe(NodeRuntime.runMain);
Effect.void.pipe(
  run,
);
const unused = run;
const hold = (work: unknown): unknown => work;
hold(run);
`;

const configured = `import { runMain as run } from "@effect/platform-node/NodeRuntime";
import { Effect, pipe } from "effect";
const settings = { disableErrorReporting: true };
const unused = run(settings);
run();
run(settings)(Effect.void);
pipe(Effect.void, run(settings));
`;

const unrelated = `import { runMain as run } from "@effect/platform-node/NodeRuntime";
import { Effect } from "effect";
run(Effect.void);
const handlers = { run: () => 1 };
handlers.run();
const handle = (run: () => number): number => run();
handle(handlers.run);
`;

const lookalikes = `import { NodeRuntime } from "./runtime.ts";
import { runMain } from "@effect/platform-node";
import { runMain as run } from "@effect/platform-node/NodeRuntime";
import { hydrateRoot } from "react-dom/client";
export { createRoot } from "react-dom/client";
const createRoot = (element: unknown): unknown => element;
NodeRuntime.runMain(1);
NodeRuntime.run(1);
NodeRuntime.load().run(1);
runMain(1);
createRoot(1);
hydrateRoot(document.body, null);
`;

const exportedAndRenamed = `export { runMain as intercept } from "@effect/platform-node/NodeRuntime";
import { runMain as run } from "@effect/platform-node/NodeRuntime";
import { runMain, intercept } from "./fake.ts";
import { Effect } from "effect";
run(Effect.void);
runMain(1);
intercept(1);
`;

describe("the entry points of a file", () => {
  it.effect("records each runMain imported from @effect/platform-node, however it's imported", () =>
    entries(inShell(`${shell}/main.ts`), runtimes, [
      ["runMain", 5],
      ["runMain", 6],
      ["runMain", 7],
    ]),
  );

  it.effect("records each createRoot imported from react-dom/client, in its layer", () =>
    entries({ layer: "ui", path: "packages/ui/src/main.tsx", root: "packages/ui" }, roots, [
      ["createRoot", 5, true],
      ["createRoot", 7, true],
      ["createRoot", 9, false],
    ]),
  );

  it.effect("records runMain as a pipe step but ignores unrelated references", () =>
    entries(inShell(`${shell}/main.ts`), pointFree, [
      ["runMain", 4],
      ["runMain", 6],
    ]),
  );

  it.effect("records configured runtime starts when the configured function is applied", () =>
    entries(inShell(`${shell}/main.ts`), configured, [
      ["runMain", 6],
      ["runMain", 7],
    ]),
  );

  it.effect("ignores a property name and a parameter that spell the imported name", () =>
    entries(inShell(`${shell}/main.ts`), unrelated, [["runMain", 3]]),
  );

  it.effect("records no call of the same name from elsewhere", () =>
    entries(inShell(`${shell}/main.ts`), lookalikes, []),
  );

  it.effect(
    "does not identify a re-export or a renamed import's original spelling as an entry",
    () => entries(inShell(`${shell}/main.ts`), exportedAndRenamed, [["runMain", 5]]),
  );
});
