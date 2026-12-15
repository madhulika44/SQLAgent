"""Tests for rules taught from the UI: storage per database, and the prompt."""

import pytest

from app import business_rules, prompts
from app.connections import ConnectionProfile

SHOP = ConnectionProfile("localhost", "Shop")
OTHER = ConnectionProfile("localhost", "Other")


@pytest.fixture(autouse=True)
def rules_file(tmp_path, monkeypatch):
    """Each test gets its own empty rules file."""
    monkeypatch.setattr(business_rules, "RULES_FILE", tmp_path / "rules.json")


def test_rules_are_saved_per_database():
    business_rules.add_rule(SHOP, "Late means more than 45 minutes.", "How many late deliveries?")
    assert [r["text"] for r in business_rules.list_rules(SHOP)] == ["Late means more than 45 minutes."]
    assert business_rules.list_rules(OTHER) == []


def test_same_database_with_another_login_shares_rules():
    business_rules.add_rule(SHOP, "Revenue = SubTotal.")
    assert business_rules.list_rules(ConnectionProfile("LOCALHOST", "shop", auth="windows"))


def test_duplicate_rules_are_rejected():
    business_rules.add_rule(SHOP, "Revenue = SubTotal.")
    with pytest.raises(ValueError):
        business_rules.add_rule(SHOP, "revenue  =  subtotal.")


def test_delete_rule():
    rule = business_rules.add_rule(SHOP, "Revenue = SubTotal.")
    assert business_rules.delete_rule(SHOP, rule["id"]) is True
    assert business_rules.list_rules(SHOP) == []
    assert business_rules.delete_rule(SHOP, rule["id"]) is False


def test_taught_rules_go_into_the_prompt_and_win():
    prompt = prompts.build_system_prompt("## T", "Shop", 200, "Revenue = TotalDue.", ["Revenue = SubTotal."])
    assert "- Revenue = SubTotal." in prompt
    assert "override" in prompt
    assert prompt.index("Revenue = TotalDue.") < prompt.index("- Revenue = SubTotal.")
