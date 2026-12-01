import type { Context, ESTree, Rule, Scope, Variable } from "@oxlint/plugins";

const bases: ReadonlyMap<string, ReadonlySet<string>> = new Map([
  ["Context", new Set(["Service"])],
  ["Data", new Set(["Class", "Error", "TaggedClass", "TaggedError"])],
  ["Schema", new Set(["Class", "TaggedClass", "TaggedError"])],
]);

const lookup = (scope: Scope | null, name: string): Variable | undefined =>
  scope === null ? undefined : (scope.set.get(name) ?? lookup(scope.upper, name));

const named = (name: ESTree.IdentifierName | ESTree.StringLiteral): string =>
  name.type === "Identifier" ? name.name : name.value;

const effectBases = (variable: Variable | undefined): ReadonlySet<string> | undefined => {
  const definition = variable?.defs[0];
  if (definition === undefined) {
    return undefined;
  }
  const { node, parent } = definition;
  if (parent?.type !== "ImportDeclaration") {
    return undefined;
  }
  const source = parent.source.value;
  if (node.type === "ImportSpecifier" && source === "effect") {
    return bases.get(named(node.imported));
  }
  if (node.type === "ImportNamespaceSpecifier" && source.startsWith("effect/")) {
    return bases.get(source.slice("effect/".length));
  }
  return undefined;
};

const constructorOf = (base: ESTree.Expression): ESTree.Expression =>
  base.type === "CallExpression" ? constructorOf(base.callee) : base;

const isEffectBase = (context: Context, node: ESTree.Class): boolean => {
  if (node.superClass === null) {
    return false;
  }
  const base = constructorOf(node.superClass);
  if (base.type !== "MemberExpression" || base.computed || base.property.type !== "Identifier") {
    return false;
  }
  switch (base.object.type) {
    case "Identifier":
      return (
        effectBases(lookup(context.sourceCode.getScope(node), base.object.name))?.has(
          base.property.name,
        ) === true
      );
  }
  return false;
};

export const noPlainClass: Readonly<Rule> = {
  create: (context) => {
    const check = (node: ESTree.Class): void => {
      if (!isEffectBase(context, node)) {
        context.report({ messageId: "plain", node });
      }
    };
    return { ClassDeclaration: check, ClassExpression: check };
  },
  meta: {
    docs: {
      description:
        "Allow a class only when it extends a Schema, Data or Context class imported from effect.",
    },
    messages: {
      plain:
        "Plain class: extend Schema.Class, Schema.TaggedClass, Schema.TaggedError, a Data class or a Context service from effect, or use a plain value.",
    },
    type: "problem",
  },
};
