import type { ESTree, Rule, SourceCode, Variable } from "@oxlint/plugins";

type Source = "global" | "json" | "fetch" | "body-class" | "body" | "body-promise";

const globals: ReadonlyMap<string, Source> = new Map([
  ["globalThis", "global"],
  ["window", "global"],
  ["self", "global"],
  ["global", "global"],
  ["JSON", "json"],
  ["fetch", "fetch"],
  ["Response", "body-class"],
  ["Request", "body-class"],
]);

const propertyName = (key: ESTree.Node, computed: boolean): string | undefined => {
  if (!computed && key.type === "Identifier") {
    return key.name;
  }
  return key.type === "Literal" && typeof key.value === "string" ? key.value : undefined;
};

const propertySource = (object: Source | undefined, name: string | undefined): Source | undefined =>
  object === "global" && name !== undefined ? globals.get(name) : undefined;

type Identifier = ESTree.Node & { readonly name: string };

const binding = (code: SourceCode, node: Identifier): Variable | undefined => {
  for (let scope = code.getScope(node); ; scope = scope.upper) {
    const variable = scope.set.get(node.name);
    if (variable !== undefined || scope.upper === null) {
      return variable;
    }
  }
};

const bodyType = (code: SourceCode, type: ESTree.TSType | undefined): boolean => {
  if (type?.type !== "TSTypeReference") {
    return false;
  }
  const name = type.typeName;
  if (name.type === "Identifier") {
    const [definition] = binding(code, name)?.defs ?? [];
    return globals.get(name.name) === "body-class" && definition === undefined;
  }
  return (
    name.type === "TSQualifiedName" &&
    name.left.type === "Identifier" &&
    name.left.name === "globalThis" &&
    globals.get(name.right.name) === "body-class"
  );
};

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
  for (const entry of pattern.properties) {
    if (entry.type === "Property" && entry.value === name) {
      return propertySource(source, propertyName(entry.key, entry.computed));
    }
  }
  return undefined;
};

interface Lookup {
  readonly code: SourceCode;
  readonly seen: ReadonlyArray<Variable>;
}

type ReadSource = (node: ESTree.Node | null, lookup: Lookup) => Source | undefined;

const identifierSource = (
  read: ReadSource,
  node: Identifier,
  { code, seen }: Lookup,
): Source | undefined => {
  const variable = binding(code, node);
  const [definition] = variable?.defs ?? [];
  if (variable === undefined || definition === undefined) {
    return globals.get(node.name);
  }
  if (seen.includes(variable) || variable.references.some((ref) => ref.isWrite() && !ref.init)) {
    return undefined;
  }
  if (bodyType(code, definition.name.typeAnnotation?.typeAnnotation)) {
    return "body";
  }
  const declaration = definition.node;
  return declaration.type === "VariableDeclarator"
    ? extractedSource(
        declaration.id,
        definition.name,
        read(declaration.init, { code, seen: [...seen, variable] }),
      )
    : undefined;
};

const callSource = (read: ReadSource, callee: ESTree.Node, lookup: Lookup): Source | undefined => {
  if (read(callee, lookup) === "fetch") {
    return "body-promise";
  }
  if (callee.type !== "MemberExpression") {
    return undefined;
  }
  const receiver = read(callee.object, lookup);
  const name = propertyName(callee.property, callee.computed);
  if (receiver === "body" && name === "clone") {
    return "body";
  }
  return receiver === "body-class" &&
    ["error", "json", "redirect"].some((method) => method === name)
    ? "body"
    : undefined;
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
    case "ParenthesizedExpression":
    case "TSNonNullExpression":
    case "TSSatisfiesExpression": {
      return sourceOf(node.expression, lookup);
    }
    case "TSAsExpression":
    case "TSTypeAssertion": {
      return bodyType(lookup.code, node.typeAnnotation)
        ? "body"
        : sourceOf(node.expression, lookup);
    }
    case "AwaitExpression": {
      const source = sourceOf(node.argument, lookup);
      return source === "body-promise" ? "body" : source;
    }
    case "NewExpression": {
      return sourceOf(node.callee, lookup) === "body-class" ? "body" : undefined;
    }
    case "CallExpression": {
      return callSource(sourceOf, node.callee, lookup);
    }
    default: {
      return undefined;
    }
  }
};

const message = (source: Source | undefined, name: string | undefined): string | undefined => {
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
      sourceOf(node, { code: context.sourceCode, seen: [] });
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
      if (node.type !== "ObjectPattern" || source === undefined) {
        return;
      }
      for (const entry of node.properties) {
        if (entry.type === "Property") {
          const name = propertyName(entry.key, entry.computed);
          report(entry, source, name);
          pattern(entry.value, propertySource(source, name));
        }
      }
    };
    return {
      AssignmentExpression(node): void {
        pattern(node.left, read(node.right));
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
