from typing import Final, NotRequired, TypedDict
lazy from collections.abc import Sequence

import tree_sitter_rust
from checks.base.schema import JsonValue, Malformed
from checks.runtime.decoder import decode_yaml
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from standards_testkit.helpers import STANDARDS
from tree_sitter import Language

RULES: Final = STANDARDS / "packages/rust/config/rules/rules"

ALLOWED: Final = FrozenOrderedSet((
    "abstract_type",
    "array_expression",
    "array_type",
    "assignment_expression",
    "async_block",
    "attribute",
    "attribute_item",
    "await_expression",
    "base_field_initializer",
    "binary_expression",
    "block",
    "boolean_literal",
    "bounded_type",
    "break_expression",
    "call_expression",
    "captured_pattern",
    "char_literal",
    "closure_expression",
    "compound_assignment_expr",
    "const_item",
    "else_clause",
    "empty_statement",
    "enum_item",
    "enum_variant",
    "expression_statement",
    "field_declaration",
    "field_expression",
    "field_initializer",
    "field_pattern",
    "float_literal",
    "for_expression",
    "function_item",
    "function_type",
    "generic_function",
    "generic_pattern",
    "generic_type",
    "generic_type_with_turbofish",
    "identifier",
    "if_expression",
    "impl_item",
    "inner_attribute_item",
    "integer_literal",
    "let_declaration",
    "lifetime",
    "lifetime_parameter",
    "loop_expression",
    "macro_invocation",
    "match_expression",
    "mod_item",
    "mut_pattern",
    "negative_literal",
    "or_pattern",
    "parameter",
    "parenthesized_expression",
    "primitive_type",
    "range_expression",
    "range_pattern",
    "raw_string_literal",
    "reference_expression",
    "reference_pattern",
    "reference_type",
    "remaining_field_pattern",
    "scoped_identifier",
    "scoped_type_identifier",
    "self_parameter",
    "shebang",
    "shorthand_field_initializer",
    "slice_pattern",
    "source_file",
    "string_literal",
    "struct_expression",
    "struct_item",
    "struct_pattern",
    "trait_bounds",
    "try_expression",
    "tuple_expression",
    "tuple_pattern",
    "tuple_struct_pattern",
    "tuple_type",
    "type_identifier",
    "type_parameter",
    "unary_expression",
    "unit_expression",
    "unit_type",
    "use_declaration",
    "visibility_modifier",
))

PARTS: Final = FrozenOrderedSet((
    "arguments",
    "closure_parameters",
    "crate",
    "declaration_list",
    "enum_variant_list",
    "escape_sequence",
    "extern_modifier",
    "field_declaration_list",
    "field_identifier",
    "field_initializer_list",
    "fragment_specifier",
    "function_modifiers",
    "label",
    "let_condition",
    "macro_rule",
    "match_arm",
    "match_block",
    "match_pattern",
    "metavariable",
    "mutable_specifier",
    "ordered_field_declaration_list",
    "parameters",
    "qualified_type",
    "removed_trait_bound",
    "scoped_use_list",
    "self",
    "shorthand_field_identifier",
    "string_content",
    "super",
    "token_binding_pattern",
    "token_repetition",
    "token_repetition_pattern",
    "token_tree",
    "token_tree_pattern",
    "type_arguments",
    "type_parameters",
    "use_bounds",
    "use_list",
    "where_predicate",
))

COMMENTS: Final = FrozenOrderedSet((
    "block_comment",
    "doc_comment",
    "inner_doc_comment_marker",
    "line_comment",
    "outer_doc_comment_marker",
))

DENIED: Final = FrozenOrderedDict({
    "associated_type": (
        "construct-item-trait-type",
        "construct-item-foreign-type",
    ),
    "bracketed_type": (
        "construct-expr-path-qualified",
        "construct-type-path-qualified",
    ),
    "const_block": ("construct-expr-const-block", "construct-pat-const"),
    "const_parameter": ("construct-generics-const-param",),
    "continue_expression": ("construct-expr-continue",),
    "dynamic_type": ("dyn",),
    "extern_crate_declaration": ("construct-item-extern-crate",),
    "for_lifetimes": ("construct-generics-hrtb",),
    "foreign_mod_item": ("construct-item-foreign-mod",),
    "function_signature_item": (
        "construct-item-trait-fn",
        "construct-item-foreign-fn",
    ),
    "gen_block": ("construct-unknown-expr",),
    "higher_ranked_trait_bound": ("construct-generics-hrtb",),
    "index_expression": ("construct-expr-index",),
    "let_chain": ("construct-expr-let",),
    "macro_definition": ("construct-item-macro-rules",),
    "never_type": ("construct-type-never",),
    "pointer_type": ("construct-type-ptr",),
    "ref_pattern": ("construct-pat-ident-ref", "shared-pattern"),
    "return_expression": ("construct-expr-return",),
    "static_item": (
        "construct-item-static",
        "construct-item-static-mut",
        "construct-item-foreign-static",
    ),
    "trait_item": ("construct-item-trait",),
    "try_block": ("construct-expr-try-block",),
    "type_binding": ("construct-generics-assoc-binding",),
    "type_cast_expression": ("construct-expr-cast",),
    "type_item": (
        "construct-item-type",
        "construct-item-impl-type",
        "construct-item-trait-type",
    ),
    "union_item": ("construct-item-union",),
    "unsafe_block": ("construct-expr-unsafe",),
    "use_as_clause": ("construct-item-use-rename",),
    "use_wildcard": ("construct-item-use-glob",),
    "variadic_parameter": ("construct-item-fn-variadic",),
    "where_clause": ("construct-generics-where",),
    "while_expression": ("construct-expr-while", "construct-expr-while-let"),
    "yield_expression": ("construct-expr-yield",),
})


class Alternative(TypedDict, extra_items=JsonValue):
    kind: NotRequired[str]


class Matcher(TypedDict, extra_items=JsonValue):
    kind: NotRequired[str]
    any: NotRequired[Sequence[Alternative]]


class RuleFile(TypedDict, extra_items=JsonValue):
    rule: Matcher


def grammar_kinds() -> FrozenOrderedSet[str]:
    rust = Language(tree_sitter_rust.language())
    named = (
        rust.node_kind_for_id(kind)
        for kind in range(rust.node_kind_count)
        if rust.node_kind_is_named(kind) and rust.node_kind_is_visible(kind)
    )
    return FrozenOrderedSet(sorted(kind for kind in named if kind is not None))


def matched_kinds(rule: str) -> FrozenOrderedSet[str]:
    decoded = decode_yaml((RULES / f"{rule}.yml").read_text(), RuleFile)
    assert not isinstance(decoded, Malformed), decoded.message
    matcher = decoded.get("rule")
    return FrozenOrderedSet((
        *(kind for kind in (matcher.get("kind"),) if kind is not None),
        *(
            kind
            for alternative in matcher.get("any", ())
            for kind in (alternative.get("kind"),)
            if kind is not None
        ),
    ))


def test_every_grammar_kind_is_allowed_or_denied() -> None:
    classified = (*ALLOWED, *PARTS, *COMMENTS, *DENIED)
    assert [kind for kind in grammar_kinds() if kind not in classified] == []


def test_every_classified_kind_is_in_the_grammar() -> None:
    kinds = grammar_kinds()
    classified = (*ALLOWED, *PARTS, *COMMENTS, *DENIED)
    assert [kind for kind in classified if kind not in kinds] == []


def test_a_kind_has_one_class() -> None:
    classified = FrozenList((*ALLOWED, *PARTS, *COMMENTS, *DENIED))
    assert len(FrozenOrderedSet(classified)) == len(classified)


def test_each_denied_kind_is_matched_by_its_rules() -> None:
    assert [
        (kind, rule)
        for kind, rules in DENIED.items()
        for rule in rules
        if kind not in matched_kinds(rule)
    ] == []
