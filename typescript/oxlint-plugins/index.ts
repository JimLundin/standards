import type { Plugin } from "@oxlint/plugins";
import { noModuleState } from "./rules/no-module-state.ts";
import { noUntypedJson } from "./rules/no-untyped-json.ts";
import { readonlyMembers } from "./rules/readonly-members.ts";
import { readonlyTypes } from "./rules/readonly-types.ts";

const standards: Readonly<Plugin> = {
  meta: { name: "standards" },
  rules: {
    "no-module-state": noModuleState,
    "no-untyped-json": noUntypedJson,
    "readonly-members": readonlyMembers,
    "readonly-types": readonlyTypes,
  },
};

export default standards;
