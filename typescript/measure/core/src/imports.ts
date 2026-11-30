import type { Syntax } from "./syntax.ts";

interface Reference {
  readonly module: string;
  readonly path: ReadonlyArray<string>;
}

interface Binding {
  readonly local: string;
  readonly module: string;
  readonly names: ReadonlyArray<string>;
}

const NONE = 0;
const FIRST = 0;
const NEXT = 1;
const LAST = -1;

const names = (node: Syntax): ReadonlyArray<string> => node.children.map((child) => child.name);

const specified = (specifier: Syntax, module: string): ReadonlyArray<Binding> => {
  const spelled = names(specifier);
  return spelled.slice(LAST).map((local) => ({ local, module, names: spelled.slice(FIRST, NEXT) }));
};

const bound = (clause: Syntax, module: string): ReadonlyArray<Binding> =>
  clause.children.flatMap((child): ReadonlyArray<Binding> => {
    switch (child.kind) {
      case "identifier": {
        return [{ local: child.name, module, names: [] }];
      }
      case "namespace": {
        return names(child).map((local) => ({ local, module, names: [] }));
      }
      default: {
        return child.children.flatMap((specifier) => specified(specifier, module));
      }
    }
  });

const imported = (declaration: Syntax): ReadonlyArray<Binding> =>
  declaration.children
    .filter((child) => child.kind === "string")
    .flatMap((module) => declaration.children.flatMap((clause) => bound(clause, module.name)));

const spelled = (node: Syntax): ReadonlyArray<string> => {
  if (node.kind === "identifier") {
    return node.imported ? [node.name] : [];
  }
  if (node.kind !== "property") {
    return [];
  }
  const head = node.children.slice(FIRST, NEXT).flatMap((target) => spelled(target));
  return head.length === NONE
    ? []
    : [...head, ...node.children.slice(LAST).map((name) => name.name)];
};

const bindings = (file: Syntax): ReadonlyArray<Binding> =>
  file.children
    .filter((child) => child.kind === "import")
    .flatMap((declaration) => imported(declaration));

const resolved = (known: ReadonlyArray<Binding>, node: Syntax): Reference | undefined => {
  const [local, ...rest] = spelled(node);
  const binding = known.find((each) => each.local === local);
  return binding === undefined
    ? undefined
    : { module: binding.module, path: [...binding.names, ...rest] };
};

const refersTo = (reference: Reference, { module, path }: Reference): boolean =>
  reference.module === module && String(reference.path) === String(path);

export { bindings, refersTo, resolved };
export type { Binding, Reference };
