import { describe, it } from "@effect/vitest";
import { entriesOf, inShell, shell } from "#test/entries";
import { sharedProject } from "#test/project";

const entries = entriesOf(sharedProject());

const runtimes = `import { NodeRuntime } from "@effect/platform-node";
import { runMain as run } from "@effect/platform-node/NodeRuntime";
import * as Runtime from "@effect/platform-node/NodeRuntime";
import { Effect } from "effect";
NodeRuntime.runMain(Effect.void);
run(Effect.void);
Runtime?.runMain(Effect.void);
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

const pipedRuntimes = `import { NodeRuntime } from "@effect/platform-node";
import { runMain as run } from "@effect/platform-node/NodeRuntime";
import { Effect } from "effect";
import { pipe } from "effect/Function";
pipe(Effect.void, NodeRuntime.runMain);
Effect.void.pipe(Effect.asVoid, run);
pipe(Effect.void, run(Effect.void));
const keep = (...work: ReadonlyArray<unknown>): unknown => work;
keep(Effect.void, run);
const holder = { keep };
holder.keep(run);
`;

describe("the entry points of a file", () => {
  it.effect("records each runMain imported from @effect/platform-node, however it's imported", () =>
    entries(inShell(`${shell}/main.ts`), runtimes, [
      ["runMain", 5],
      ["runMain", 6],
      ["runMain", 7],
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

  it.effect("records runMain piped through effect/Function, but not the steps around it", () =>
    entries(inShell(`${shell}/main.ts`), pipedRuntimes, [
      ["runMain", 5],
      ["runMain", 6],
      ["runMain", 7],
    ]),
  );
});
