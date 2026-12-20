"""MCP client tests for get_quiz, submit_quiz_result and record_recall."""

import json
from typing import Any

import pytest
from mcp import Client

from selfmentor_mcp.server import server

pytestmark = [pytest.mark.db, pytest.mark.anyio]

NOTE = {
    "text": "Rerank retrieved passages.",
    "author": "learner",
    "sources": ["course"],
}
QUESTIONS = [
    {"question": "Why rerank?", "answer": "Precision"},
    {
        "question": "Which model?",
        "answer": "cross-encoder",
        "choices": ["bi-encoder", "cross-encoder"],
    },
]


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


async def _saved() -> dict[str, Any]:
    args = {
        "title": "Reranking",
        "category": "rag",
        "note": NOTE,
        "quiz_questions": QUESTIONS,
    }
    return (await _ok("save_concept", args))["concept"]


async def test_descriptions_guide_the_review() -> None:
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert "before you reveal" in tools["get_quiz"].description
    assert "review_note" in tools["submit_quiz_result"].description
    for name in ("get_quiz", "submit_quiz_result", "record_recall"):
        assert tools[name].output_schema


async def test_get_quiz_for_a_concept_and_due(tool_env: Any) -> None:
    concept = await _saved()
    one = await _ok("get_quiz", {"target": concept["id"]})
    assert one["mode"] == "concept"
    [entry] = one["concepts"]
    assert [q["answer"] for q in entry["questions"]] == ["Precision", "cross-encoder"]
    assert entry["questions"][1]["choices"] == ["bi-encoder", "cross-encoder"]
    assert entry["questions"][0]["note_id"] == concept["notes"][0]["id"]

    due = await _ok("get_quiz", {"target": "due", "limit": 1})
    assert (due["mode"], due["remaining_due"]) == ("due", 1)
    assert len(due["concepts"][0]["questions"]) == 1


async def test_submit_wrong_then_right() -> None:
    concept = await _saved()
    [entry] = (await _ok("get_quiz", {"target": concept["id"]}))["concepts"]
    first, second = (q["id"] for q in entry["questions"])
    wrong = await _ok(
        "submit_quiz_result",
        {"question_id": first, "correct": False, "learner_answer": "speed"},
    )
    assert (wrong["status"], wrong["box"]) == ("recorded", 1)
    assert wrong["review_note"]["text"] == NOTE["text"]
    right = await _ok("submit_quiz_result", {"question_id": second, "correct": True})
    assert (right["box"], right["score"], right["review_note"]) == (2, 0.13, None)
    assert right["progress"]["quiz_attempts"] == 2


async def test_record_recall() -> None:
    concept = await _saved()
    body = await _ok(
        "record_recall",
        {"concept_id": concept["id"], "grade": "partial", "gaps": ["no cross-encoder"]},
    )
    assert body["status"] == "recorded"
    assert (
        body["progress"]["recall_count"],
        body["progress"]["last_recall_grade"],
    ) == (
        1,
        "partial",
    )
    assert body["progress"]["due_for_review"] is True


@pytest.mark.parametrize(
    ("name", "args", "field"),
    [
        ("get_quiz", {"target": "soon"}, "target"),
        ("get_quiz", {"target": "due", "limit": 50}, "limit"),
        ("submit_quiz_result", {"question_id": 1}, "correct"),
        ("record_recall", {"concept_id": 1, "grade": "great", "gaps": []}, "grade"),
        ("record_recall", {"concept_id": 1, "grade": "solid"}, "gaps"),
    ],
)
async def test_invalid_input(name: str, args: dict[str, Any], field: str) -> None:
    error = await _err(name, args)
    assert (error["code"], error["field"]) == ("invalid_input", field)


async def test_not_found_errors() -> None:
    assert (await _err("get_quiz", {"target": 999}))["code"] == "concept_not_found"
    error = await _err("submit_quiz_result", {"question_id": 999, "correct": True})
    assert error["code"] == "question_not_found"
    error = await _err(
        "record_recall", {"concept_id": 999, "grade": "solid", "gaps": []}
    )
    assert error["code"] == "concept_not_found"
