import type { ESTree, Rule, Scope, Variable } from "@oxlint/plugins";

const lookup = (scope: Scope | null, name: string): Variable | undefined =>
  scope === null ? undefined : (scope.set.get(name) ?? lookup(scope.upper, name));

const isReact = (variable: Variable | undefined): boolean => {
  const [definition] = variable?.defs ?? [];
  if (
    definition?.type !== "ImportBinding" ||
    definition.parent?.type !== "ImportDeclaration" ||
    definition.parent.importKind === "type" ||
    definition.parent.source.value !== "react"
  ) {
    return false;
  }
  const { node } = definition;
  return (
    node.type === "ImportDefaultSpecifier" ||
    node.type === "ImportNamespaceSpecifier" ||
    (node.type === "ImportSpecifier" &&
      node.importKind !== "type" &&
      (node.imported.type === "Identifier" ? node.imported.name : node.imported.value) ===
        "default")
  );
};

const propertyName = (property: ESTree.Node, computed: boolean): string | undefined => {
  if (!computed && property.type === "Identifier") {
    return property.name;
  }
  return property.type === "Literal" && typeof property.value === "string"
    ? property.value
    : undefined;
};

export const noReactEffectHook: Readonly<Rule> = {
  create(context) {
    return {
      MemberExpression(node): void {
        const { object, property, computed } = node;
        if (object.type !== "Identifier") {
          return;
        }
        const name = propertyName(property, computed);
        if (
          (name === "useEffect" || name === "useLayoutEffect") &&
          isReact(lookup(context.sourceCode.getScope(node), object.name))
        ) {
          context.report({ messageId: "inAtoms", node });
        }
      },
    };
  },
  meta: {
    type: "problem",
    messages: { inAtoms: "Run this effect in an atom of effect/reactivity." },
  },
};
