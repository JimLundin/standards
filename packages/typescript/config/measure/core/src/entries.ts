import type { Call, Syntax } from "./syntax.ts";
import { bindings, refersTo, resolved } from "./imports.ts";
import type { Reference } from "./imports.ts";

type Entry =
  | {
      readonly call: "runMain";
      readonly line: number;
      readonly start?: number | undefined;
      readonly provider?: undefined;
    }
  | {
      readonly call: "createRoot";
      readonly line: number;
      readonly start?: number | undefined;
      readonly provider: boolean;
    };

const RUN_MAIN: ReadonlyArray<Reference> = [
  { module: "@effect/platform-node", path: ["NodeRuntime", "runMain"] },
  { module: "@effect/platform-node/NodeRuntime", path: ["runMain"] },
];
const CREATE_ELEMENT: Readonly<Reference> = { module: "react", path: ["createElement"] };
const ROOT: Readonly<Reference> = { module: "react-dom/client", path: ["createRoot"] };
const PROVIDER: Readonly<Reference> = { module: "@effect/atom-react", path: ["RegistryProvider"] };
const PIPE: ReadonlyArray<Reference> = [
  { module: "effect", path: ["pipe"] },
  { module: "effect/Function", path: ["pipe"] },
];
const EMPTY = 0;
const FIRST = 0;
const MEMBER = 1;
const NEXT = 1;
const RENDER = "render";

const constantStart = (constant: boolean, start: number | undefined): number | undefined =>
  constant ? start : undefined;

const RUNTIME_MODULES: ReadonlySet<string> = new Set(RUN_MAIN.map(({ module }) => module));

type Identifies = (node: Syntax | undefined, targets: ReadonlyArray<Reference>) => boolean;

const pipeSteps = (
  target: Syntax,
  args: ReadonlyArray<Syntax>,
  identifies: Identifies,
): ReadonlyArray<Syntax> => {
  if (target.kind === "property" && target.children[MEMBER].name === "pipe") {
    return args;
  }
  const skipped = identifies(target, PIPE) ? NEXT : args.length;
  return args.slice(skipped);
};

const JSX_CHILDREN: ReadonlySet<Syntax["kind"]> = new Set([
  "jsx",
  "jsx-expression",
  "jsx-fragment",
  "jsx-text",
]);

const jsxChildren = (nodes: ReadonlyArray<Syntax>): ReadonlyArray<Syntax> =>
  nodes.filter(({ kind }) => JSX_CHILDREN.has(kind));

const rendersValue = (value: Syntax | undefined): boolean => {
  switch (value?.kind) {
    case undefined:
    case "empty-child": {
      return false;
    }
    case "identifier": {
      return value.name !== "undefined";
    }
    case "array": {
      return value.children.some((child) => rendersValue(child));
    }
    case "jsx-text":
    case "string": {
      return value.name.trim() !== "";
    }
    case "jsx-expression": {
      const [expression] = value.children;
      return rendersValue(expression);
    }
    case "jsx-fragment": {
      return jsxChildren(value.children).some((child) => rendersValue(child));
    }
    default: {
      return true;
    }
  }
};

const childrenProp = ({ kind, children }: Syntax): boolean => {
  const [, value] = children;
  return (
    (kind === "jsx-attribute" || kind === "property-assignment") &&
    children.findIndex(({ name }) => name === "children") === FIRST &&
    rendersValue(value)
  );
};

const jsxProvider = (element: Syntax, identifies: Identifies): boolean => {
  const opening =
    element.children.find(({ kind }) => kind === "jsx-opening")?.children ?? element.children;
  const [tag] = opening;
  if (!identifies(tag, [PROVIDER])) {
    return false;
  }
  const children = jsxChildren(element.children).filter((child) => {
    switch (child.kind) {
      case "jsx-text": {
        return child.name.trim() !== "";
      }
      case "jsx-expression": {
        return child.children.length > EMPTY;
      }
      default: {
        return true;
      }
    }
  });
  if (children.length > EMPTY) {
    return children.some((child) => rendersValue(child));
  }
  return opening.flatMap((part) => part.children).some((child) => childrenProp(child));
};

const createdProvider = (element: Syntax, identifies: Identifies): boolean => {
  const [create, tag, props, ...children] = element.children;
  if (!identifies(create, [CREATE_ELEMENT]) || !identifies(tag, [PROVIDER])) {
    return false;
  }
  return children.length > EMPTY
    ? children.some((child) => rendersValue(child))
    : props?.children.some((child) => childrenProp(child)) === true;
};

const hasProvider = (element: Syntax, identifies: Identifies): boolean =>
  element.kind === "jsx" ? jsxProvider(element, identifies) : createdProvider(element, identifies);

const wrappedRoot = (node: Call, identifies: Identifies): number | undefined => {
  const [target, element] = node.children;
  if (target.kind !== "property" || element === undefined) {
    return undefined;
  }
  const [root, member] = target.children;
  if (member.name !== RENDER || !hasProvider(element, identifies)) {
    return undefined;
  }
  return root.kind === "call" ? root.start : target.receiverStart;
};

const calls = (node: Syntax): ReadonlyArray<Call> => [
  ...node.children.flatMap(calls),
  ...(node.kind === "call" ? [node] : []),
];

const configuredRuntime = (node: Syntax, identifies: Identifies): boolean =>
  node.returnsFunction === true && identifies(node.children.at(FIRST), RUN_MAIN);

const runtimeSteps = (node: Call, identifies: Identifies): ReadonlyArray<Syntax> => {
  const [target, ...args] = node.children;
  const direct =
    configuredRuntime(target, identifies) ||
    (node.returnsFunction !== true && identifies(target, RUN_MAIN));
  return [
    ...(direct ? [target] : []),
    ...pipeSteps(target, args, identifies).filter(
      (step) => identifies(step, RUN_MAIN) || configuredRuntime(step, identifies),
    ),
  ];
};

const entries = (file: Syntax): ReadonlyArray<Entry> => {
  const known = bindings(file);
  const identifies: Identifies = (node, targets) => {
    const reference = node === undefined ? undefined : resolved(known, node);
    return reference !== undefined && targets.some((target) => refersTo(reference, target));
  };
  const invocations = calls(file);
  const wrapped = new Set(invocations.map((node) => wrappedRoot(node, identifies)));
  return invocations.flatMap((node): ReadonlyArray<Entry> => {
    const [target] = node.children;
    if (identifies(target, [ROOT])) {
      return [
        {
          call: "createRoot",
          line: node.line,
          provider: wrapped.has(node.start),
          start: node.start,
        },
      ];
    }
    return runtimeSteps(node, identifies).map((step) => ({
      call: "runMain",
      line: step.line,
      start: step.start,
    }));
  });
};

export { RENDER, RUNTIME_MODULES, constantStart, entries };
export type { Entry };
