"""Tests for the MCP server shell: startup and the JSON error results."""

import json
from typing import Annotated

import pytest
from mcp import Client
from pydantic import BaseModel, Field

from pulsar_mcp.errors import PulsarError
from pulsar_mcp.server import PulsarServer, server, tool_errors


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Echo(BaseModel):
    title: str


def _demo_server() -> PulsarServer:
    demo = PulsarServer(name="demo")

    @demo.tool()
    @tool_errors
    def fail(title: str) -> Echo:
        """Always fails with a structured error."""
        raise PulsarError("invalid_input", "Title is blank.", field="title")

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
async def test_pulsar_error_is_a_json_error_result() -> None:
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
