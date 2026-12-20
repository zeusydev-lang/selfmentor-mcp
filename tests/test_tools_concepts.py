"""MCP client tests for the save_concept and add_note tools."""

import json
from typing import Any

import pytest
from mcp import Client

from selfmentor_mcp.server import server

pytestmark = [pytest.mark.db, pytest.mark.anyio]

NOTE = {
    "text": "Retrieve relevant passages, then generate from them.",
    "author": "learner",
    "sources": ["Lewis et al. 2020"],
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


async def _err(name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await _call(name, args)
    assert result.is_error
    return json.loads(result.content[0].text)


def _save_args(**overrides: Any) -> dict[str, Any]:
    return {
        "title": "Retrieval-Augmented Generation",
        "category": "rag",
        "note": NOTE,
        "aliases": ["RAG"],
        **overrides,
    }


async def test_tools_listed_with_schemas() -> None:
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    for name in ("save_concept", "add_note"):
        assert tools[name].description
        assert tools[name].output_schema["properties"]["status"]
    save = tools["save_concept"]
    assert set(save.input_schema["required"]) == {"title", "category", "note"}
    assert "acronym" in save.input_schema["properties"]["aliases"]["description"]
    note_doc = save.input_schema["properties"]["note"]["description"]
    assert "author learner" in note_doc and "author claude" in note_doc


async def test_save_returns_structured_saved(tool_env: Any) -> None:
    body = await _ok("save_concept", _save_args())
    assert body["status"] == "saved"
    concept = body["concept"]
    assert concept["title"] == "Retrieval-Augmented Generation"
    assert concept["aliases"] == ["RAG"]
    assert [n["author"] for n in concept["notes"]] == ["learner"]
    assert concept["score"] is None
    assert concept["created_at"] == tool_env().isoformat().replace("+00:00", "Z")


async def test_add_note_returns_structured_updated() -> None:
    saved = await _ok("save_concept", _save_args())
    concept_id = saved["concept"]["id"]
    body = await _ok(
        "add_note",
        {
            "concept_id": concept_id,
            "text": "The retriever and generator can be trained together.",
            "author": "claude",
            "sources": ["Lewis et al. 2020", "course notes"],
            "quiz_questions": [
                {"question": "What does R stand for?", "answer": "Retrieval"}
            ],
        },
    )
    assert body["status"] == "updated"
    concept = body["concept"]
    assert [n["author"] for n in concept["notes"]] == ["learner", "claude"]
    assert concept["sources"] == ["Lewis et al. 2020", "course notes"]
    assert (concept["has_quiz"], concept["score"]) == (True, 0)


async def test_missing_sources_error() -> None:
    error = await _err("save_concept", _save_args(note={**NOTE, "sources": []}))
    assert error["code"] == "missing_sources"
    assert error["field"] == "note.sources"
    assert error["message"]


async def test_out_of_scope_error() -> None:
    error = await _err(
        "save_concept", _save_args(title="Photosynthesis", category="biology")
    )
    assert error["code"] == "out_of_scope"
    assert len(error["details"]["categories"]) == 9


async def test_duplicate_concept_error() -> None:
    first = await _ok("save_concept", _save_args())
    error = await _err("save_concept", _save_args(title="rag", aliases=[]))
    assert error["code"] == "duplicate_concept"
    assert error["details"]["concept_id"] == first["concept"]["id"]
    assert "add_note" in error["message"]


@pytest.mark.parametrize(
    ("name", "args", "field"),
    [
        ("save_concept", {"title": ""}, "title"),
        ("save_concept", {"note": {**NOTE, "author": "teacher"}}, "note.author"),
        ("save_concept", {"note": {**NOTE, "text": "  "}}, "note.text"),
    ],
)
async def test_invalid_input_errors(
    name: str, args: dict[str, Any], field: str
) -> None:
    error = await _err(name, _save_args(**args))
    assert (error["code"], error["field"]) == ("invalid_input", field)


async def test_add_note_errors() -> None:
    saved = await _ok("save_concept", _save_args())
    concept_id = saved["concept"]["id"]
    too_long = await _err(
        "add_note",
        {
            "concept_id": concept_id,
            "text": "x" * 8001,
            "author": "learner",
            "sources": ["s"],
        },
    )
    assert (too_long["code"], too_long["field"]) == ("invalid_input", "text")
    assert "8000" in too_long["message"]
    nothing = await _err("add_note", {"concept_id": concept_id})
    assert nothing["code"] == "invalid_input"
    unknown = await _err("add_note", {"concept_id": 999, "aliases": ["x"]})
    assert unknown["code"] == "concept_not_found"
