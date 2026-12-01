import { bindings, refersTo, resolved } from "./imports.ts";
import type { Reference } from "./imports.ts";
import type { Syntax } from "./syntax.ts";

type Entry =
  | { readonly call: "runMain"; readonly line: number; readonly start?: number | undefined }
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
const MEMBER = 1;
const RENDER = "render";

const isMountReceiver = (identifier: boolean, member: string): boolean =>
  identifier && member === RENDER;

const constantStart = (constant: boolean, start: number | undefined): number | undefined =>
  constant ? start : undefined;

const isRuntimeModule = (module: string): boolean =>
  RUN_MAIN.some((target) => target.module === module);

type Identifies = (node: Syntax | undefined, targets: ReadonlyArray<Reference>) => boolean;

const pipeSteps = (
  target: Syntax | undefined,
  args: ReadonlyArray<Syntax>,
  identifies: Identifies,
): ReadonlyArray<Syntax> => {
  if (target?.kind === "property" && target.children[MEMBER].name === "pipe") {
    return args;
  }
  const [, ...steps] = args;
  return identifies(target, PIPE) ? steps : [];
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
  const [name, value] = children;
  return (
    (kind === "jsx-attribute" || kind === "property-assignment") &&
    name?.name === "children" &&
    rendersValue(value)
  );
};

const jsxProvider = (element: Syntax, identifies: Identifies): boolean => {
  const [first, ...nested] = element.children;
  const opening = first?.kind === "jsx-opening" ? first.children : element.children;
  const [tag] = opening;
  if (!identifies(tag, [PROVIDER])) {
    return false;
  }
  const children = jsxChildren(nested).filter((child) => {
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
  const props = opening.find((child) => child.kind === "jsx-attributes");
  return props?.children.some((child) => childrenProp(child)) === true;
};

const createdProvider = (element: Syntax, identifies: Identifies): boolean => {
  const [create, tag, props, ...children] = element.children;
  if (!identifies(create, [CREATE_ELEMENT]) || !identifies(tag, [PROVIDER])) {
    return false;
  }
  return children.length > EMPTY
    ? children.some((child) => rendersValue(child))
    : props?.kind === "object" && props.children.some((child) => childrenProp(child));
};

const hasProvider = (element: Syntax, identifies: Identifies): boolean => {
  switch (element.kind) {
    case "jsx": {
      return jsxProvider(element, identifies);
    }
    case "call": {
      return createdProvider(element, identifies);
    }
    default: {
      return false;
    }
  }
};

const wrappedRoot = (node: Syntax, identifies: Identifies): number | undefined => {
  const [target, element] = node.children;
  if (node.kind !== "call" || target?.kind !== "property" || element === undefined) {
    return undefined;
  }
  const [root, member] = target.children;
  if (member.name !== RENDER || !hasProvider(element, identifies)) {
    return undefined;
  }
  return root.kind === "call" ? root.start : target.receiverStart;
};

const calls = (node: Syntax): ReadonlyArray<Syntax> =>
  node.kind === "import"
    ? []
    : [...node.children.flatMap(calls), ...(node.kind === "call" ? [node] : [])];

const configuredRuntime = (node: Syntax, identifies: Identifies): boolean =>
  node.kind === "call" &&
  node.returnsFunction === true &&
  identifies(node.children.at(EMPTY), RUN_MAIN);

const runtimeSteps = (node: Syntax, identifies: Identifies): ReadonlyArray<Syntax> => {
  const [target, ...args] = node.children;
  const direct =
    target !== undefined &&
    args.length > EMPTY &&
    (configuredRuntime(target, identifies) ||
      (node.returnsFunction !== true && identifies(target, RUN_MAIN)));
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
          provider: node.start !== undefined && wrapped.has(node.start),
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

export { constantStart, entries, isMountReceiver, isRuntimeModule };
export type { Entry };
