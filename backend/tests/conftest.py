"""
Shared test helpers.

FakeRouter stands in for the real LLM router: it replays scripted replies,
so agent tests are fast, free, and give the same result every time.
"""

import pytest

from app import business_rules, observability
from app.llm.base import LLMResponse
from app.llm.router import RouterResult


class FakeRouter:
    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.received: list[list] = []        # the messages sent on each call

    def generate(self, system_prompt, messages):
        self.received.append(list(messages))
        return RouterResult(LLMResponse(self.replies.pop(0), "fake", "scripted", 1))


@pytest.fixture(autouse=True)
def no_saved_rules(monkeypatch, tmp_path):
    """Tests never read or write the real business_rules.json."""
    monkeypatch.setattr(business_rules, "RULES_FILE", tmp_path / "business_rules.json")


@pytest.fixture(autouse=True)
def no_langfuse(monkeypatch):
    """Tests never send traces to Langfuse, even when .env has the keys."""
    monkeypatch.setattr(observability, "get_langfuse", lambda: None)


@pytest.fixture
def fake_router():
    return FakeRouter
