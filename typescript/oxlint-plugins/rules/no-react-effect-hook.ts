import type { ESTree, Rule, Scope, Variable } from "@oxlint/plugins";

const lookup = (scope: Scope | null, name: string): Variable | undefined =>
  scope === null ? undefined : (scope.set.get(name) ?? lookup(scope.upper, name));

const isReact = (variable: Variable | undefined): boolean => {
  const definition = variable?.defs[0];
  if (definition === undefined) {
    return false;
  }
  const { node, parent } = definition;
  if (
    parent?.type !== "ImportDeclaration" ||
    parent.importKind === "type" ||
    parent.source.value !== "react"
  ) {
    return false;
  }
  // The scope manager pairs an import declaration with the specifier that defines the binding.
  const specifier = node as ESTree.ImportDeclarationSpecifier;
  switch (specifier.type) {
    case "ImportDefaultSpecifier":
    case "ImportNamespaceSpecifier":
      return true;
    case "ImportSpecifier":
      return (
        specifier.importKind !== "type" &&
        (specifier.imported.type === "Identifier"
          ? specifier.imported.name
          : specifier.imported.value) === "default"
      );
  }
};

const propertyKey = ({ property, computed }: ESTree.MemberExpression) => {
  switch (property.type) {
    case "Identifier":
      return computed ? undefined : property.name;
    case "Literal":
      return property.value;
  }
  return undefined;
};

export const noReactEffectHook: Readonly<Rule> = {
  create(context) {
    return {
      MemberExpression(node): void {
        const { object } = node;
        switch (object.type) {
          case "Identifier": {
            const name = propertyKey(node);
            if (
              (name === "useEffect" || name === "useLayoutEffect") &&
              isReact(lookup(context.sourceCode.getScope(node), object.name))
            ) {
              context.report({ messageId: "inAtoms", node });
            }
          }
        }
      },
    };
  },
  meta: {
    messages: { inAtoms: "Run this effect in an atom of effect/reactivity." },
    type: "problem",
  },
};
