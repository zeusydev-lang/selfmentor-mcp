"""The pulsar MCP server: a personal library of AI engineering concepts.

Run it over stdio:
  uv run pulsar-mcp

The server never calls an LLM. The calling Claude summarizes notes, drafts note
versions, writes and grades quiz questions, and judges whether a topic is in
scope; the server stores data, enforces the rules and schedules reviews.

Every failure the caller can act on comes back as an error result whose text is
a JSON object: {"code": ..., "message": ..., "field": ..., "details": ...}.
"""

import functools
import json
from collections.abc import Callable
from typing import Any, cast

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError

from pulsar_mcp.errors import PulsarError, invalid_input

INSTRUCTIONS = (
    "A personal library of AI engineering concepts, written in the learner's own "
    "notes. The notes are the source of truth: summarize from them, not from your "
    "own knowledge. Let the learner try to recall a topic before you show what's "
    "saved. Every tool returns JSON; errors are JSON objects with a `code`."
)


def error_result(error: PulsarError) -> CallToolResult:
    """An MCP error result whose only content is the error's JSON."""
    text = json.dumps(error.to_dict())
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)


class PulsarServer(MCPServer):
    """MCPServer that reports rejected tool arguments as `invalid_input` JSON.

    The SDK validates arguments against the input schema before a tool runs and
    reports failures as plain text. This keeps them in the same JSON shape as
    every other error.
    """

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Any = None
    ) -> Any:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            cause = exc.__cause__
            if not isinstance(exc, UnexpectedToolError) and isinstance(
                cause, ValidationError
            ):
                return error_result(invalid_input(cause))
            raise


def tool_errors[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    """Return a PulsarError (or a validation error in the body) as a JSON error.

    The wrapper keeps the tool's signature and return annotation, so its input
    and output schemas are unchanged; the SDK passes a CallToolResult through.
    """

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except PulsarError as error:
            return cast(R, error_result(error))
        except ValidationError as error:
            return cast(R, error_result(invalid_input(error)))

    return wrapper


server = PulsarServer(name="pulsar", instructions=INSTRUCTIONS)


def main() -> None:
    """Start the server over stdio."""
    server.run("stdio")


if __name__ == "__main__":
    main()
