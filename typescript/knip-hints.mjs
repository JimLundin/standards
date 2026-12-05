const named = (identifier) =>
  identifier instanceof RegExp ? identifier.source : String(identifier);

export default ({ configurationHints, write }) => {
  write(
    JSON.stringify(
      configurationHints.map(({ type, identifier, workspaceName, configKey }) => ({
        type,
        identifier: named(identifier),
        workspace: configKey ?? workspaceName ?? null,
      })),
    ),
  );
};
