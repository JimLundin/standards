from typing import TYPE_CHECKING
lazy from collections.abc import Sequence

from ordered.types import FrozenOrderedDict

from checks.core import (
    attribution,
    clippy,
    doc_links,
    glossary,
    immutability,
    knip,
    policy,
    purity,
    python_source,
    rust_api,
    rust_core,
    rust_layers,
    rust_shell,
    rust_test_evidence,
    script_mode,
    sides,
    slop,
    structure,
    tool_config,
    tsgolint,
    typescript_api,
    typescript_entry,
    typescript_layers,
    typescript_stale,
    units,
    verification,
    workflows,
)
from checks.core.values import required

if TYPE_CHECKING:
    from checks.core.values import Inputs, Outcome, Request

TOOLS = FrozenOrderedDict({
    "clippy-config": (clippy.request, clippy.run),
    "compiler-config": (tsgolint.merged_request, tsgolint.merged),
    "core-libraries": (rust_layers.request, rust_layers.run),
    "doc-links": (doc_links.request, doc_links.run),
    "glossary": (glossary.request, glossary.run),
    "immutability": (python_source.request, immutability.run),
    "knip-config": (knip.request, knip.run),
    "knip-stale": (knip.stale_request, knip.stale),
    "mode": (script_mode.request, script_mode.run),
    "oxlint-validate": (policy.oxlint_validate_request, policy.oxlint_validate),
    "passed": (attribution.request, attribution.run),
    "policy": (policy.request, policy.run),
    "purity": (purity.request, purity.run),
    "rust-api": (rust_api.request, rust_api.run),
    "rust-core": (rust_core.request, rust_core.run),
    "rust-flaky": (
        rust_test_evidence.flaky_request,
        rust_test_evidence.flaky_run,
    ),
    "rust-mutation": (
        rust_test_evidence.mutation_request,
        rust_test_evidence.mutation_run,
    ),
    "rust-roots": (rust_shell.roots_request, rust_shell.roots),
    "rust-shell": (rust_shell.request, rust_shell.run),
    "rust-shell-share": (rust_shell.request, rust_shell.share_run),
    "sides": (sides.request, sides.run),
    "slop": (slop.request, slop.run),
    "structure": (python_source.request, structure.run),
    "typescript-api": (typescript_api.request, typescript_api.run),
    "typescript-entry": (typescript_entry.request, typescript_entry.run),
    "typescript-layers": (typescript_layers.request, typescript_layers.run),
    "typescript-audit-globs": (
        tool_config.exceptions_only,
        typescript_stale.globs,
    ),
    "typescript-lint-stale": (
        typescript_stale.lint_request,
        typescript_stale.lint,
    ),
    "typescript-knip-stale": (
        typescript_stale.knip_request,
        typescript_stale.knip,
    ),
    "typescript-mutation-stale": (
        typescript_stale.mutation_request,
        typescript_stale.mutation,
    ),
    "typescript-shell": (
        rust_shell.typescript_request,
        rust_shell.typescript_run,
    ),
    "typescript-shell-share": (
        rust_shell.typescript_request,
        rust_shell.typescript_share_run,
    ),
    "units": (units.request, units.run),
    "verify-plan": (verification.request, verification.run),
    "workflows": (workflows.request, workflows.run),
    **tool_config.COMMANDS,
})


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    tool, *rest = arguments
    prepare, _ = required(TOOLS, tool)
    return prepare(rest, inputs)


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    tool, *rest = arguments
    _, execute = required(TOOLS, tool)
    return execute(rest, inputs)
