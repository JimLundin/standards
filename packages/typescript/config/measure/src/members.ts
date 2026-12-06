import type { Checker, NodeHandle } from "typescript/unstable/sync";
import type { Declared, Member, Syntax } from "@standards/measure-core";
import type { Node, SourceFile } from "typescript/unstable/ast";
import { members as declaredMembers } from "@standards/measure-core";
import { getTouchingPropertyName } from "typescript/unstable/ast";

interface Reader {
  readonly checker: Checker;
  readonly file: SourceFile;
  readonly relative: (path: string) => string;
}

const resolved = (handle: NodeHandle): Node | undefined => handle.resolve();

const declares = (declarations: ReadonlySet<Node | undefined>, node: Node | undefined): boolean =>
  [node, node?.parent].some((candidate) => declarations.has(candidate));

const referencesOf = (
  { checker, file, relative }: Reader,
  start: number,
): ReadonlyArray<string> => {
  const name = getTouchingPropertyName(file, start);
  const entries = checker.getReferencedSymbolsForNode(name, start);
  const declarations = new Set([name, ...entries.map(({ definition }) => resolved(definition))]);
  return [
    ...new Set(
      entries
        .flatMap(({ references }) => references)
        .filter((reference) => !declares(declarations, reference.resolve()))
        .map(({ path }) => relative(path)),
    ),
  ].toSorted();
};

const memberOf = (reader: Reader, { kind, line, member, start }: Declared): Member => ({
  character: reader.file.getLineAndCharacterOfPosition(start).character,
  kind,
  line,
  member,
  references: referencesOf(reader, start),
});

const members = (reader: Reader, syntax: Syntax): ReadonlyArray<Member> =>
  declaredMembers(syntax).map((found) => memberOf(reader, found));

export { members };
