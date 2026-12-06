from checks.base.catalog import CORE, catalog


def test_a_catalog_keeps_its_language_and_the_core_rules() -> None:
    rules = catalog("go", ())
    assert rules.language == "go"
    assert rules.entries == CORE
