import type { Definition, ESTree, Rule } from "@oxlint/plugins";
import { definitionOf } from "./bindings.ts";

const isReactSpecifier = (specifier: ESTree.ImportDeclarationSpecifier): boolean =>
  specifier.type !== "ImportSpecifier" ||
  (specifier.importKind !== "type" &&
    (specifier.imported.type === "Identifier"
      ? specifier.imported.name
      : specifier.imported.value) === "default");

const isReact = (definition: Definition | undefined): boolean => {
  if (
    definition?.parent?.type !== "ImportDeclaration" ||
    definition.parent.importKind === "type" ||
    definition.parent.source.value !== "react"
  ) {
    return false;
  }
  return definition.parent.specifiers.some(
    (specifier) => specifier === definition.node && isReactSpecifier(specifier),
  );
};

type PropertyKey = string | boolean | number | bigint | RegExp | null;
const propertyKey = ({ property, computed }: ESTree.MemberExpression): PropertyKey => {
  if (property.type === "Literal") {
    return property.value;
  }
  return property.type === "Identifier" && !computed && property.name;
};

export const noReactEffectHook: Readonly<Rule> = {
  create(context) {
    return {
      MemberExpression(node): void {
        const name = propertyKey(node);
        if (name === "useEffect" || name === "useLayoutEffect") {
          const scope = context.sourceCode.getScope(node.object);
          if (isReact(definitionOf(scope, node.object))) {
            context.report({ messageId: "inAtoms", node });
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
