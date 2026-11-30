import { bindings, refersTo, resolved } from "./imports.ts";
import type { Reference } from "./imports.ts";
import type { Syntax } from "./syntax.ts";

const FIRST = 0;
const NEXT = 1;

type Call = "createRoot" | "runMain";

interface Entry {
  readonly call: Call;
  readonly line: number;
}

const ENTRIES: ReadonlyArray<readonly [Call, Reference]> = [
  ["runMain", { module: "@effect/platform-node", path: ["NodeRuntime", "runMain"] }],
  ["runMain", { module: "@effect/platform-node/NodeRuntime", path: ["runMain"] }],
  ["createRoot", { module: "react-dom/client", path: ["createRoot"] }],
];

const expressions = (node: Syntax): ReadonlyArray<Syntax> => {
  if (node.kind === "identifier") {
    return [node];
  }
  if (node.kind === "property") {
    return [node, ...node.children.slice(FIRST, NEXT).flatMap((target) => expressions(target))];
  }
  return node.kind === "import" ? [] : node.children.flatMap((child) => expressions(child));
};

const entries = (file: Syntax): ReadonlyArray<Entry> => {
  const known = bindings(file);
  return expressions(file).flatMap((node) => {
    const reference = resolved(known, node);
    return reference === undefined
      ? []
      : ENTRIES.flatMap(([call, entry]) =>
          refersTo(reference, entry) ? [{ call, line: node.line }] : [],
        );
  });
};

export { entries };
export type { Entry };
