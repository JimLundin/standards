import type { ESTree, Rule, SourceCode, Variable } from "@oxlint/plugins";

type Source =
  | "global"
  | "json"
  | "fetch"
  | "require"
  | "body-class"
  | "body"
  | "body-promise"
  | `module:${string}`;

const csvMethods = ["parse", "parseFile", "parseStream", "parseString"] as const;
const v8Methods = ["DefaultDeserializer", "Deserializer", "deserialize"] as const;

const parsers: ReadonlyMap<string, ReadonlyArray<string>> = new Map<string, ReadonlyArray<string>>([
  ["module:@fast-csv/parse", csvMethods],
  ["module:csv-parse", ["parse"]],
  ["module:csv-parse/sync", ["parse"]],
  ["module:fast-csv", csvMethods],
  ["module:js-yaml", ["load", "loadAll", "safeLoad", "safeLoadAll"]],
  ["module:json5", ["parse"]],
  ["module:node:v8", v8Methods],
  ["module:papaparse", ["parse"]],
  ["module:v8", v8Methods],
  ["module:yaml", ["parse"]],
]);

const globals: ReadonlyMap<string, Source> = new Map([
  ["globalThis", "global"],
  ["window", "global"],
  ["self", "global"],
  ["global", "global"],
  ["JSON", "json"],
  ["fetch", "fetch"],
  ["require", "require"],
  ["Response", "body-class"],
  ["Request", "body-class"],
]);

const propertyName = (key: ESTree.Node, computed: boolean): string | undefined => {
  if (!computed && key.type === "Identifier") {
    return key.name;
  }
  return key.type === "Literal" && typeof key.value === "string" ? key.value : undefined;
};

const moduleSource = (node: ESTree.Node | undefined): Source | undefined => {
  const name = node === undefined ? undefined : propertyName(node, true);
  const source = `module:${name}` as const;
  return parsers.has(source) ? source : undefined;
};

const importedSource = (node: ESTree.Node): Source | undefined =>
  node.parent?.type === "ImportDeclaration" && node.parent.importKind !== "type"
    ? moduleSource(node.parent.source)
    : undefined;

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
  if (object === "global" && name !== undefined) {
    return globals.get(name);
  }
  return name === "default" && object?.startsWith("module:") === true ? object : undefined;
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
    : moduleBinding(declaration);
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
    return moduleSource(requested);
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
    case "NewExpression":
    case "CallExpression": {
      return invokedSource(sourceOf, node, lookup);
    }
    case "ImportExpression": {
      return moduleSource(node.source);
    }
    default: {
      return undefined;
    }
  }
};

const message = (source: Source | undefined, name: string | undefined): string | undefined => {
  if (source !== undefined && name !== undefined && parsers.get(source)?.includes(name) === true) {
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
