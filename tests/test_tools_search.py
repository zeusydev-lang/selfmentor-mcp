"""MCP client tests for search_knowledge and the near-duplicate guard."""

import json
from typing import Any

import pytest
from mcp import Client

from selfmentor_mcp.server import server

pytestmark = [pytest.mark.db, pytest.mark.anyio]

NOTE = {
    "text": "Retrieve passages, then generate.",
    "author": "learner",
    "sources": ["s"],
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _env(tool_env: Any) -> None:
    """Every test here talks to the test database."""


async def _call(name: str, args: dict[str, Any]) -> Any:
    async with Client(server) as client:
        return await client.call_tool(name, args)


async def _ok(name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await _call(name, args)
    assert not result.is_error, result.content[0].text
    return result.structured_content


async def _save(title: str, category: str = "rag", **kw: Any) -> dict[str, Any]:
    args = {
        "title": title,
        "category": category,
        "note": NOTE,
        "confirm_new": True,
        **kw,
    }
    return (await _ok("save_concept", args))["concept"]


async def _search(query: str) -> dict[str, Any]:
    return await _ok("search_knowledge", {"query": query})


async def test_found_by_title_gives_recall_first_and_all_notes() -> None:
    saved = await _save("Retrieval-Augmented Generation", aliases=["RAG"])
    for i in range(2):
        await _ok(
            "add_note",
            {
                "concept_id": saved["id"],
                "text": f"Note {i + 2}.",
                "author": "claude",
                "sources": ["s"],
            },
        )
    body = await _search("Retrieval-Augmented Generation")
    assert body["status"] == "found"
    assert body["next_step"]["action"] == "recall_first"
    assert [n["text"] for n in body["concept"]["notes"]] == [
        "Retrieve passages, then generate.",
        "Note 2.",
        "Note 3.",
    ]
    assert body["candidates"] == []
    assert body["progress"]["quiz_attempts"] == 0


async def test_subject_is_in_every_result() -> None:
    body = await _search("how do volcanoes work")
    assert body["status"] == "not_found"
    assert body["subject"]["id"] == "ai-engineering"
    assert len(body["subject"]["categories"]) == 9
    assert (body["concept"], body["progress"], body["related"]) == (None, None, [])
    assert body["next_step"]["action"] == "save_new"


async def test_concept_without_quiz_shows_null_scores() -> None:
    await _save("Embeddings", category="embeddings")
    body = await _search("embeddings")
    assert body["concept"]["has_quiz"] is False
    assert body["concept"]["score"] is None
    assert body["progress"]["best_score"] is None
    assert body["progress"]["due_for_review"] is False


async def test_close_and_several() -> None:
    await _save("Retrieval-Augmented Generation")
    close = await _search("RAG")
    assert close["status"] == "close"
    assert close["concept"]["title"] == "Retrieval-Augmented Generation"
    assert close["next_step"]["action"] == "show"
    assert "alias" in close["next_step"]["instructions"]

    await _save("Vector database", category="data")
    await _save("Vector search")
    several = await _search("vector")
    assert (several["status"], several["concept"]) == ("several", None)
    assert {c["title"] for c in several["candidates"]} == {
        "Vector database",
        "Vector search",
    }


async def test_blank_query_errors() -> None:
    result = await _call("search_knowledge", {"query": "   "})
    assert result.is_error
    error = json.loads(result.content[0].text)
    assert (error["code"], error["field"]) == ("invalid_input", "query")


async def test_possible_duplicate_lists_candidates_then_confirm() -> None:
    rag = await _save("Retrieval-Augmented Generation")
    args = {"title": "RAG", "category": "rag", "note": NOTE}
    result = await _call("save_concept", args)
    assert result.is_error
    error = json.loads(result.content[0].text)
    assert error["code"] == "possible_duplicate"
    assert error["details"]["candidates"] == [
        {"id": rag["id"], "title": rag["title"], "category": "rag"}
    ]
    body = await _ok("save_concept", {**args, "confirm_new": True})
    assert body["status"] == "saved"
