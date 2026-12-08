from standards_typescript.rules.tsx import tsx_twin


def test_a_typescript_rules_twin_is_the_same_rule_for_tsx() -> None:
    rule = (
        "id: schema-any\nlanguage: typescript\nrule:\n  pattern: Schema.Any\n"
    )
    assert tsx_twin(rule) == rule.replace("typescript", "tsx")


def test_a_twin_leaves_typescript_elsewhere_in_the_rule_alone() -> None:
    rule = "id: x\nlanguage: TypeScript\nmessage: typescript code\n"
    assert tsx_twin(rule) == "id: x\nlanguage: tsx\nmessage: typescript code\n"
