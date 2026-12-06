import { describe, it } from "@effect/vitest";
import { entriesOf, inUi } from "#test/entries";
import { sharedProject } from "#test/project";

const entries = entriesOf(sharedProject());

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

const providerContent = `import { createRoot as mount } from "react-dom/client";
import { RegistryProvider as Provider } from "@effect/atom-react";
const app = <main />;
mount(document.body).render(<Provider children={app} />);
mount(document.body).render(<Provider>Welcome</Provider>);
mount(document.body).render(<Provider children={<main />}> </Provider>);
mount(document.body).render(<Provider><> </></Provider>);
mount(document.body).render(<Provider>{[" "]}</Provider>);
mount(document.body).render(<Provider><><main />{null}</></Provider>);
mount(document.body).render(<Provider><main />{null}</Provider>);
mount(document.body).render(<Provider other={<main />} />);
mount(document.body).render(<main><Provider><main /></Provider></main>);
mount(document.body).render(<section><main /></section>);
mount(document.body).render(app);
mount(document.body).render();
mount(document.body).hydrate(<Provider><main /></Provider>);
`;

const createdContent = `import { createElement as element } from "react";
import { createRoot as mount } from "react-dom/client";
import { RegistryProvider as Provider } from "@effect/atom-react";
mount(document.body).render(element(Provider));
mount(document.body).render(element(Provider, null, element("main"), null));
mount(document.body).render(element(Provider, { other: element("main") }));
mount(document.body).render(element(Provider, { other: 1, children: element("main") }));
mount(document.body).render(element(Provider, { children() { return null; } }));
`;

describe("the React roots of a file", () => {
  it.effect("records each createRoot imported from react-dom/client, in its layer", () =>
    entries(inUi, roots, [
      ["createRoot", 5, true],
      ["createRoot", 7, true],
      ["createRoot", 9, false],
    ]),
  );
});

describe("children of RegistryProvider", () => {
  it.effect("requires an aliased provider to wrap JSX children or an explicit children prop", () =>
    entries(inUi, providerChildren, [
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
    ]),
  );

  it.effect("recognizes a provider made by an aliased React createElement", () =>
    entries(inUi, createdElements, [
      ["createRoot", 4, false],
      ["createRoot", 5, false],
      ["createRoot", 6, true],
      ["createRoot", 7, true],
      ["createRoot", 8, false],
      ["createRoot", 10, false],
    ]),
  );
});

describe("what a RegistryProvider's children render", () => {
  it.effect("judges what a provider's children render and ignores what isn't its children", () =>
    entries(inUi, providerContent, [
      ["createRoot", 4, true],
      ["createRoot", 5, true],
      ["createRoot", 6, true],
      ["createRoot", 7, false],
      ["createRoot", 8, false],
      ["createRoot", 9, true],
      ["createRoot", 10, true],
      ["createRoot", 11, false],
      ["createRoot", 12, false],
      ["createRoot", 13, false],
      ["createRoot", 14, false],
      ["createRoot", 15, false],
      ["createRoot", 16, false],
    ]),
  );

  it.effect("judges what a created provider's children render", () =>
    entries(inUi, createdContent, [
      ["createRoot", 4, false],
      ["createRoot", 5, true],
      ["createRoot", 6, false],
      ["createRoot", 7, true],
      ["createRoot", 8, false],
    ]),
  );
});
