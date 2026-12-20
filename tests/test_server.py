"""Tests for the MCP server shell: startup and the JSON error results."""

import json
from typing import Annotated

import pytest
from mcp import Client
from pydantic import BaseModel, Field

from selfmentor_mcp.db import PROJECT_ROOT
from selfmentor_mcp.errors import SelfMentorError
from selfmentor_mcp.server import SelfMentorServer, server, tool_errors


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Echo(BaseModel):
    title: str


def _demo_server() -> SelfMentorServer:
    demo = SelfMentorServer(name="demo")

    @demo.tool()
    @tool_errors
    def fail(title: str) -> Echo:
        """Always fails with a structured error."""
        raise SelfMentorError("invalid_input", "Title is blank.", field="title")

    @demo.tool()
    @tool_errors
    def echo(title: Annotated[str, Field(max_length=5)]) -> Echo:
        """Returns its input."""
        return Echo(title=title)

    @demo.tool()
    @tool_errors
    def crash() -> Echo:
        """Fails with an unexpected exception."""
        raise RuntimeError("secret internal detail")

    return demo


def _error_body(result: object) -> dict:
    assert result.is_error
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_server_starts_and_lists_tools() -> None:
    async with Client(server) as client:
        result = await client.list_tools()
    assert isinstance(result.tools, list)


@pytest.mark.anyio
async def test_selfmentor_error_is_a_json_error_result() -> None:
    async with Client(_demo_server()) as client:
        result = await client.call_tool("fail", {"title": ""})
    assert _error_body(result) == {
        "code": "invalid_input",
        "message": "Title is blank.",
        "field": "title",
    }


@pytest.mark.anyio
async def test_rejected_arguments_are_invalid_input_json() -> None:
    async with Client(_demo_server()) as client:
        result = await client.call_tool("echo", {"title": "far too long"})
    body = _error_body(result)
    assert body["code"] == "invalid_input"
    assert body["field"] == "title"
    assert "far too long" not in result.content[0].text  # the value isn't echoed


@pytest.mark.anyio
async def test_missing_argument_is_invalid_input_json() -> None:
    async with Client(_demo_server()) as client:
        result = await client.call_tool("echo", {})
    assert _error_body(result)["field"] == "title"


@pytest.mark.anyio
async def test_success_keeps_schemas_and_structured_result() -> None:
    async with Client(_demo_server()) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        result = await client.call_tool("echo", {"title": "RAG"})
    assert tools["echo"].input_schema["required"] == ["title"]
    assert tools["echo"].output_schema["properties"]["title"]["type"] == "string"
    assert not result.is_error
    assert result.structured_content == {"title": "RAG"}


@pytest.mark.anyio
async def test_unexpected_crash_hides_its_details() -> None:
    async with Client(_demo_server()) as client:
        result = await client.call_tool("crash", {})
    assert result.is_error
    assert "secret internal detail" not in result.content[0].text


SIX_TOOLS = {
    "search_knowledge",
    "save_concept",
    "add_note",
    "get_quiz",
    "submit_quiz_result",
    "record_recall",
}


@pytest.mark.anyio
async def test_exactly_the_six_tools_each_with_schemas() -> None:
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
    assert {tool.name for tool in tools} == SIX_TOOLS
    assert len(tools) == 6
    for tool in tools:
        assert tool.description, tool.name
        assert tool.input_schema["type"] == "object", tool.name
        assert tool.output_schema and tool.output_schema["type"] == "object", tool.name


def test_mcp_json_launches_the_server() -> None:
    config = json.loads((PROJECT_ROOT / ".mcp.json").read_text(encoding="utf-8"))
    entry = config["mcpServers"]["selfmentor"]
    assert (entry["command"], entry["args"]) == ("uv", ["run", "selfmentor-mcp"])
    assert "env" not in entry  # the password stays in .env
