import type { ESTree, Rule, SourceCode, Variable } from "@oxlint/plugins";

import { globals, moduleSource, parsers } from "./untyped-json-sources.ts";
import type { Source } from "./untyped-json-sources.ts";

const FIRST = 0;

const propertyName = (key: ESTree.Node, computed: boolean): string | undefined => {
  switch (key.type) {
    case "Identifier": {
      return computed ? undefined : key.name;
    }
    case "Literal": {
      return String(key.value);
    }
    default:
  }
  return undefined;
};

const moduleExpression = (node: ESTree.Node | undefined): Source | undefined =>
  node === undefined ? undefined : moduleSource(propertyName(node, true));

type ImportBinding = ESTree.ImportDeclaration["specifiers"][number];

const importedSource = ({ parent }: ImportBinding): Source | undefined => {
  switch (parent.type) {
    case "ImportDeclaration": {
      return parent.importKind === "type" ? undefined : moduleSource(parent.source.value);
    }
    default:
  }
  return undefined;
};

const moduleBinding = (node: ESTree.Node): Source | undefined => {
  if (
    node.type === "ImportDefaultSpecifier" ||
    node.type === "ImportNamespaceSpecifier" ||
    (node.type === "ImportSpecifier" && propertyName(node.imported, false) === "default")
  ) {
    return importedSource(node);
  }
  return undefined;
};

const propertySource = (
  object: Source | undefined,
  name: string | undefined,
): Source | undefined => {
  if (object === "global") {
    return globals.get(name);
  }
  return name === "default" && parsers.has(object) ? object : undefined;
};

type Identifier = ESTree.Node & { readonly name: string };

const binding = (code: SourceCode, node: Identifier): Variable | undefined => {
  for (let scope = code.getScope(node); ; scope = scope.upper) {
    const variable = scope.set.get(node.name);
    if (variable !== undefined || scope.upper === null) {
      return variable;
    }
  }
};

const rootName = (name: ESTree.TSQualifiedName["left"]): string | undefined => {
  switch (name.type) {
    case "Identifier": {
      return name.name;
    }
    default:
  }
  return undefined;
};

const bodyType = (code: SourceCode, type: ESTree.TSType | undefined): Source | undefined => {
  if (type?.type !== "TSTypeReference") {
    return undefined;
  }
  const name = type.typeName;
  switch (name.type) {
    case "Identifier": {
      const definition = binding(code, name)?.defs.at(FIRST);
      return globals.get(name.name) === "body-class" && definition === undefined
        ? "body"
        : undefined;
    }
    case "TSQualifiedName": {
      return rootName(name.left) === "globalThis" && globals.get(name.right.name) === "body-class"
        ? "body"
        : undefined;
    }
    default:
  }
  return undefined;
};

type Pattern = Extract<ESTree.Node, { readonly type: "ObjectPattern" }>;
type Property = Extract<Pattern["properties"][number], { readonly type: "Property" }>;

const propertiesOf = (pattern: Pattern): ReadonlyArray<Property> =>
  pattern.properties.filter((entry) => entry.type === "Property");

const extractedSource = (
  pattern: ESTree.Node,
  name: Identifier,
  source: Source | undefined,
): Source | undefined => {
  if (pattern === name) {
    return source;
  }
  if (pattern.type !== "ObjectPattern") {
    return undefined;
  }
  const entry = propertiesOf(pattern).find((property) => property.value === name);
  return entry === undefined
    ? undefined
    : propertySource(source, propertyName(entry.key, entry.computed));
};

interface Lookup {
  readonly code: SourceCode;
  readonly seen: ReadonlySet<Variable>;
}

type ReadSource = (node: ESTree.Node | null, lookup: Lookup) => Source | undefined;

const boundSource = (
  read: ReadSource,
  variable: Variable,
  { code, seen }: Lookup,
): Source | undefined => {
  const definition = variable.defs.at(FIRST);
  if (definition === undefined) {
    return globals.get(variable.name);
  }
  if (seen.has(variable) || variable.references.some((ref) => ref.isWrite() && !ref.init)) {
    return undefined;
  }
  const typed = bodyType(code, definition.name.typeAnnotation?.typeAnnotation);
  if (typed !== undefined) {
    return typed;
  }
  const declaration = definition.node;
  return declaration.type === "VariableDeclarator"
    ? extractedSource(
        declaration.id,
        definition.name,
        read(declaration.init, { code, seen: new Set([...seen, variable]) }),
      )
    : moduleBinding(declaration);
};

const identifierSource = (
  read: ReadSource,
  node: Identifier,
  lookup: Lookup,
): Source | undefined => {
  const variable = binding(lookup.code, node);
  return variable === undefined ? globals.get(node.name) : boundSource(read, variable, lookup);
};

const memberCallSource = (
  receiver: Source | undefined,
  name: string | undefined,
): Source | undefined => {
  if (receiver === "body" && name === "clone") {
    return "body";
  }
  return receiver === "body-class" &&
    ["error", "json", "redirect"].some((method) => method === name)
    ? "body"
    : undefined;
};

const callSource = (
  read: ReadSource,
  node: ESTree.CallExpression,
  lookup: Lookup,
): Source | undefined => {
  const { callee } = node;
  const source = read(callee, lookup);
  if (source === "require") {
    const [requested] = node.arguments;
    return moduleExpression(requested);
  }
  if (source === "fetch") {
    return "body-promise";
  }
  return callee.type === "MemberExpression"
    ? memberCallSource(read(callee.object, lookup), propertyName(callee.property, callee.computed))
    : undefined;
};

const invokedSource = (
  read: ReadSource,
  node: ESTree.CallExpression | ESTree.NewExpression,
  lookup: Lookup,
): Source | undefined => {
  if (node.type === "CallExpression") {
    return callSource(read, node, lookup);
  }
  return read(node.callee, lookup) === "body-class" ? "body" : undefined;
};

const sourceOf = (node: ESTree.Node | null, lookup: Lookup): Source | undefined => {
  switch (node?.type) {
    case "Identifier": {
      return identifierSource(sourceOf, node, lookup);
    }
    case "MemberExpression": {
      return propertySource(
        sourceOf(node.object, lookup),
        propertyName(node.property, node.computed),
      );
    }
    case "ChainExpression":
    case "TSNonNullExpression":
    case "TSSatisfiesExpression": {
      return sourceOf(node.expression, lookup);
    }
    case "TSAsExpression":
    case "TSTypeAssertion": {
      return bodyType(lookup.code, node.typeAnnotation) ?? sourceOf(node.expression, lookup);
    }
    case "AwaitExpression": {
      const source = sourceOf(node.argument, lookup);
      return source === "body-promise" ? "body" : source;
    }
    case "NewExpression":
    case "CallExpression": {
      return invokedSource(sourceOf, node, lookup);
    }
    case "ImportExpression": {
      return moduleExpression(node.source);
    }
    default:
  }
  return undefined;
};

const message = (source: Source | undefined, name: string | undefined): string | undefined => {
  if (parsers.get(source)?.includes(name) === true) {
    return "Decode this payload with a declared schema at the boundary.";
  }
  const decoder =
    "Decode JSON text with Effect Schema.fromJsonString and a declared payload schema.";
  if (source === "json" && name === "parse") {
    return decoder;
  }
  return source === "body" && name === "json"
    ? `Read the body with .text(). ${decoder}`
    : undefined;
};

export const noUntypedJson: Readonly<Rule> = {
  create(context) {
    const read = (node: ESTree.Node | null): Source | undefined =>
      sourceOf(node, { code: context.sourceCode, seen: new Set() });
    const report = (
      node: ESTree.Node,
      source: Source | undefined,
      name: string | undefined,
    ): void => {
      const text = message(source, name);
      if (text !== undefined) {
        context.report({ message: text, node });
      }
    };
    const pattern = (node: ESTree.Node, source: Source | undefined): void => {
      if (node.type !== "ObjectPattern") {
        return;
      }
      for (const entry of propertiesOf(node)) {
        const name = propertyName(entry.key, entry.computed);
        report(entry, source, name);
        pattern(entry.value, propertySource(source, name));
      }
    };
    return {
      AssignmentExpression(node): void {
        pattern(node.left, read(node.right));
      },
      ImportSpecifier(node): void {
        if (node.importKind !== "type") {
          report(node, importedSource(node), propertyName(node.imported, false));
        }
      },
      MemberExpression(node): void {
        report(node, read(node.object), propertyName(node.property, node.computed));
      },
      VariableDeclarator(node): void {
        pattern(node.id, read(node.init));
      },
    };
  },
};
