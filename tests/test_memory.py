from __future__ import annotations

import json

import pytest

from bruce.memory.memory_manager import MemoryManager


@pytest.fixture
def memory_manager(sqlite_store, fake_vector_store, make_stub_provider):
    classifier = make_stub_provider(
        reply=json.dumps(
            {"remember": True, "category": "preference", "fact": "User prefers Python"}
        )
    )
    return MemoryManager(
        sqlite=sqlite_store,
        vector_store=fake_vector_store,
        classifier_provider=classifier,
        max_history_turns=10,
        max_retrieved_facts=6,
    )


def test_record_and_recall_turns(memory_manager):
    memory_manager.record_turn("s1", "user", "hello")
    memory_manager.record_turn("s1", "assistant", "hi there")

    history = memory_manager.get_recent_turns("s1")
    assert [m.content for m in history] == ["hello", "hi there"]
    assert [m.role for m in history] == ["user", "assistant"]


def test_recent_turns_scoped_by_session(memory_manager):
    memory_manager.record_turn("s1", "user", "a")
    memory_manager.record_turn("s2", "user", "b")

    assert [m.content for m in memory_manager.get_recent_turns("s1")] == ["a"]
    assert [m.content for m in memory_manager.get_recent_turns("s2")] == ["b"]


async def test_consider_for_storage_remembers_durable_fact(memory_manager):
    await memory_manager.consider_for_storage("s1", "I really prefer Python over JS", "Noted.")

    facts = memory_manager.list_facts()
    assert len(facts) == 1
    assert facts[0]["content"] == "User prefers Python"
    assert facts[0]["category"] == "preference"


async def test_consider_for_storage_skips_when_not_durable(
    sqlite_store, fake_vector_store, make_stub_provider
):
    classifier = make_stub_provider(
        reply=json.dumps({"remember": False, "category": "other", "fact": ""})
    )
    manager = MemoryManager(sqlite_store, fake_vector_store, classifier)

    await manager.consider_for_storage("s1", "what time is it", "It's 3pm")

    assert manager.list_facts() == []


async def test_consider_for_storage_survives_malformed_classifier_output(
    sqlite_store, fake_vector_store, make_stub_provider
):
    classifier = make_stub_provider(reply="not json at all")
    manager = MemoryManager(sqlite_store, fake_vector_store, classifier)

    await manager.consider_for_storage("s1", "hi", "hello")  # must not raise

    assert manager.list_facts() == []


def test_delete_fact(memory_manager):
    from bruce.memory.models import SemanticFact

    with memory_manager._sqlite.session() as db:
        db.add(SemanticFact(category="preference", content="likes tea", vector_id="v1"))

    facts = memory_manager.list_facts()
    assert len(facts) == 1
    fact_id = facts[0]["id"]

    assert memory_manager.delete_fact(fact_id) is True
    assert memory_manager.list_facts() == []
    assert memory_manager.delete_fact("does-not-exist") is False
