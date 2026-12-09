import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { writeFile } from "node:fs/promises";

const { resolve } = createRequire(import.meta.resolve("@stryker-mutator/core/package.json"));
const { commonTokens, declareFactoryPlugin, PluginKind, tokens } = await import(
  pathToFileURL(resolve("@stryker-mutator/api/plugin")).href
);

const scopeReporter = Object.assign(
  ({ jsonReporter }, files) => ({
    wrapUp() {
      const scope = Object.entries(files)
        .filter(([, { mutate }]) => mutate)
        .map(([path]) => path);
      return writeFile(`${jsonReporter.fileName}.files.json`, JSON.stringify(scope));
    },
  }),
  { inject: tokens(commonTokens.options, commonTokens.fileDescriptions) },
);

export const strykerPlugins = Object.freeze([
  declareFactoryPlugin(PluginKind.Reporter, "standards-mutation-scope", scopeReporter),
]);
