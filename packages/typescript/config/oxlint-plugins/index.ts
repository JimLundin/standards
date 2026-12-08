import type { Plugin } from "@oxlint/plugins";
import { noPlainClass } from "./rules/no-plain-class.ts";
import { noReactEffectHook } from "./rules/no-react-effect-hook.ts";
import { noUntypedJson } from "./rules/no-untyped-json.ts";

const standards: Readonly<Plugin> = {
  meta: { name: "standards" },
  rules: {
    "no-plain-class": noPlainClass,
    "no-react-effect-hook": noReactEffectHook,
    "no-untyped-json": noUntypedJson,
  },
};

export default standards;
