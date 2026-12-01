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
createRoot(document.body).render(<Provider><main /></Provider>);
export const mount = (element: HTMLElement): void => {
  const root = Client.createRoot(element);
  root.render(<Provider children={<main />} />);
  Dom.createRoot(element).render(<main />);
  const unused = createRoot;
};
`;

const providerChildren = `import { createRoot as mount } from "react-dom/client";
import { RegistryProvider as Provider } from "@effect/atom-react";
mount(document.body).render(<Provider />);
mount(document.body).render(<Provider></Provider>);
mount(document.body).render(<Provider>
  {/* Comment */}
</Provider>);
mount(document.body).render(<Provider>   </Provider>);
mount(document.body).render(<Provider children={null} />);
mount(document.body).render(<Provider><>{/* Only trivia */}</></Provider>);
mount(document.body).render(<Provider><main /></Provider>);
mount(document.body).render(<Provider children={<main />} />);
mount(document.body).render(<Provider><><main /></></Provider>);
mount(document.body).render(<Provider children={undefined} />);
mount(document.body).render(<Provider children={[]} />);
mount(document.body).render(<Provider>{["", null, false]}</Provider>);
mount(document.body).render(<Provider>{["Welcome"]}</Provider>);
mount(document.body).render(<Provider children={<main />}>{null}</Provider>);
mount(document.body).render(<Provider children={<main />}>{/* only a comment */}</Provider>);
`;

const createdElements = `import { createElement as element } from "react";
import { createRoot as mount } from "react-dom/client";
import { RegistryProvider as Provider } from "@effect/atom-react";
mount(document.body).render(element(Provider, null));
mount(document.body).render(element(Provider, null, false, null));
mount(document.body).render(element(Provider, null, element("main", null, "App")));
mount(document.body).render(element(Provider, { children: element("main") }));
mount(document.body).render(element(Provider, { children: element("main") }, null));
const pretend = (...args: ReadonlyArray<unknown>): unknown => args;
mount(document.body).render(pretend(Provider, null, element("main")));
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

describe("children of RegistryProvider", () => {
  it.effect("requires an aliased provider to wrap JSX children or an explicit children prop", () =>
    entries(
      { layer: "ui", path: "packages/ui/src/main.tsx", root: "packages/ui" },
      providerChildren,
      [
        ["createRoot", 3, false],
        ["createRoot", 4, false],
        ["createRoot", 5, false],
        ["createRoot", 8, false],
        ["createRoot", 9, false],
        ["createRoot", 10, false],
        ["createRoot", 11, true],
        ["createRoot", 12, true],
        ["createRoot", 13, true],
        ["createRoot", 14, false],
        ["createRoot", 15, false],
        ["createRoot", 16, false],
        ["createRoot", 17, true],
        ["createRoot", 18, false],
        ["createRoot", 19, true],
      ],
    ),
  );

  it.effect("recognizes a provider made by an aliased React createElement", () =>
    entries(
      { layer: "ui", path: "packages/ui/src/main.tsx", root: "packages/ui" },
      createdElements,
      [
        ["createRoot", 4, false],
        ["createRoot", 5, false],
        ["createRoot", 6, true],
        ["createRoot", 7, true],
        ["createRoot", 8, false],
        ["createRoot", 10, false],
      ],
    ),
  );
});
