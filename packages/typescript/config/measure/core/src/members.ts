import type { Kind, Syntax } from "./syntax.ts";

interface Declared {
  readonly kind: "class" | "interface" | "object";
  readonly line: number;
  readonly member: string;
  readonly start: number;
}

const HIDDEN: ReadonlySet<Kind> = new Set(["override", "private", "protected"]);
const NAMES: ReadonlySet<Kind> = new Set(["identifier", "string"]);
const OBJECT_ELEMENTS: ReadonlySet<Kind> = new Set(["member", "property-assignment", "shorthand"]);
const PRIVATE_NAME = "#";
const FIRST = 0;
const LAST = -1;

const nameOf = (node: Syntax): Syntax | undefined =>
  node.children.find((child) => NAMES.has(child.kind));

const declared = (
  kind: Declared["kind"],
  owner: Syntax | undefined,
  elements: ReadonlyArray<Syntax>,
): ReadonlyArray<Declared> =>
  elements.flatMap((element) => {
    const name = nameOf(element);
    if (owner === undefined || name === undefined || name.name.startsWith(PRIVATE_NAME)) {
      return [];
    }
    return [{ kind, line: name.line, member: `${owner.name}.${name.name}`, start: name.start }];
  });

const visible = (element: Syntax): boolean =>
  element.kind === "member" && !element.children.some((child) => HIDDEN.has(child.kind));

const classMembers = (node: Syntax): ReadonlyArray<Declared> =>
  declared(
    "class",
    nameOf(node),
    node.children.filter((element) => visible(element)),
  );

const interfaceMembers = (node: Syntax): ReadonlyArray<Declared> =>
  declared(
    "interface",
    nameOf(node),
    node.children.filter((element) => element.kind === "signature"),
  );

const unwrapped = (node: Syntax | undefined): Syntax | undefined =>
  node?.kind === "cast" ? unwrapped(node.children.at(FIRST)) : node;

const descendants = (node: Syntax, kind: Kind): ReadonlyArray<Syntax> =>
  node.children.flatMap((child) => (child.kind === kind ? [child] : descendants(child, kind)));

const exportedNames = (file: Syntax): ReadonlyArray<string | undefined> =>
  file.children
    .filter((statement) => statement.kind === "exports")
    .flatMap((statement) => descendants(statement, "export-specifier"))
    .map((specifier) => nameOf(specifier)?.name);

const exportsItself = (statement: Syntax): boolean =>
  statement.children.some((child) => child.kind === "export-keyword");

const objectMembers = (
  statement: Syntax,
  exported: ReadonlyArray<string | undefined>,
): ReadonlyArray<Declared> =>
  descendants(statement, "variable").flatMap((variable) => {
    const owner = nameOf(variable);
    const value = unwrapped(variable.children.at(LAST));
    const shown = exportsItself(statement) || exported.includes(owner?.name);
    return shown && value?.kind === "object"
      ? declared(
          "object",
          owner,
          value.children.filter((element) => OBJECT_ELEMENTS.has(element.kind)),
        )
      : [];
  });

const statementMembers = (
  statement: Syntax,
  exported: ReadonlyArray<string | undefined>,
): ReadonlyArray<Declared> => {
  switch (statement.kind) {
    case "class": {
      return classMembers(statement);
    }
    case "interface": {
      return interfaceMembers(statement);
    }
    case "other": {
      return objectMembers(statement, exported);
    }
    default: {
      return [];
    }
  }
};

const members = (file: Syntax): ReadonlyArray<Declared> => {
  const exported = exportedNames(file);
  return file.children.flatMap((statement) => statementMembers(statement, exported));
};

export { members };
export type { Declared };
