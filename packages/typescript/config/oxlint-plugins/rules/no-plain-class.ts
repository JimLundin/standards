import type { Context, Definition, ESTree, Rule } from "@oxlint/plugins";
import { definitionOf } from "./bindings.ts";

const bases: ReadonlyMap<string, ReadonlySet<string>> = new Map([
  ["Context", new Set(["Service"])],
  ["Data", new Set(["Class", "Error", "TaggedClass", "TaggedError"])],
  ["Schema", new Set(["Class", "TaggedClass", "TaggedError"])],
]);

const named = (name: ESTree.IdentifierName | ESTree.StringLiteral): string =>
  name.type === "Identifier" ? name.name : name.value;

const importedBases = (node: ESTree.Node, source: string): ReadonlySet<string> | undefined => {
  if (node.type === "ImportSpecifier" && source === "effect") {
    return bases.get(named(node.imported));
  }
  if (node.type === "ImportNamespaceSpecifier" && source.startsWith("effect/")) {
    return bases.get(source.slice("effect/".length));
  }
  return undefined;
};

const effectBases = (definition: Definition | undefined): ReadonlySet<string> | undefined => {
  if (definition?.parent?.type !== "ImportDeclaration") {
    return undefined;
  }
  return importedBases(definition.node, definition.parent.source.value);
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
  const scope = context.sourceCode.getScope(base.object);
  return effectBases(definitionOf(scope, base.object))?.has(base.property.name) === true;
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
