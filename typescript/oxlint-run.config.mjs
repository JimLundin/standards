import { pathToFileURL } from "node:url";
import process from "node:process";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";

const [node, , standard, command, virtual, source, ...args] = process.argv;
const standardUrl = pathToFileURL(standard).href;
const virtualUrl = virtual ? pathToFileURL(virtual).href : "";
const isGenerated = (url) =>
  virtualUrl !== "" && (url === virtualUrl || url.startsWith(`${virtualUrl}?`));

registerHooks({
  load(url, context, nextLoad) {
    if (isGenerated(url)) {
      return { format: "module", shortCircuit: true, source: readFileSync(source) };
    }
    return nextLoad(url, context);
  },
  resolve(specifier, context, nextResolve) {
    if (specifier === "#standards/oxlint") {
      return nextResolve(standardUrl, context);
    }
    if (specifier === "oxlint") {
      return nextResolve(specifier, { ...context, parentURL: standardUrl });
    }
    if (isGenerated(specifier)) {
      return { format: "module", shortCircuit: true, url: specifier };
    }
    return nextResolve(specifier, context);
  },
});

process.argv = [node, command, ...args];
await import(pathToFileURL(command).href);
