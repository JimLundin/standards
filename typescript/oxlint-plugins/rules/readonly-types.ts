import type { Rule } from "@oxlint/plugins";
import { collections } from "./collections.ts";

export const readonlyTypes: Readonly<Rule> = {
  create: (context) => ({
    TSArrayType: (node): void => {
      const { operator }: { readonly type: string; readonly operator?: string } = node.parent;
      if (operator !== "readonly") {
        context.report({ messageId: "mutable", node });
      }
    },
    TSTypeReference: (node): void => {
      const { name = "" }: { readonly type: string; readonly name?: string } = node.typeName;
      if (collections.has(name)) {
        context.report({ messageId: "mutable", node });
      }
    },
  }),
  meta: {
    docs: { description: "Require readonly collection types." },
    messages: {
      mutable:
        "Mutable collection type: use readonly T[], ReadonlyArray, ReadonlyMap or ReadonlySet.",
    },
    type: "problem",
  },
};
