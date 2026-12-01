import type { Definition, ESTree, Scope } from "@oxlint/plugins";

export const definitionOf = (scope: Scope, node: ESTree.Expression): Definition | undefined => {
  const ref = scope.references.find(({ identifier }) => identifier === node);
  const definitions = ref?.resolved?.defs;
  if (definitions === undefined) {
    return undefined;
  }
  const [definition] = definitions;
  return definition;
};
