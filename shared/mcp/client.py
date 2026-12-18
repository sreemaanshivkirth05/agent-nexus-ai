"""A bounded first-party adapter over the official MCP client."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx2
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema.exceptions import ValidationError as SchemaViolation
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import ValidationError

from shared.mcp.catalog import TOOL_NAMES, Target, risk, validate_url
from shared.mcp.contracts import (
    CATALOG_BYTES,
    PROTOCOL,
    REQUEST_BYTES,
    RESULT_BYTES,
    Failure,
    Object,
    PromptDefinition,
    ResourceDefinition,
    ServerID,
    ToolDefinition,
    ToolOutput,
    encode,
    fingerprint,
)


class CallFailure(Exception):
    def __init__(self, category: Failure, message: str):
        super().__init__(message)
        self.category = category


class BoundedStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream):
        self.stream = stream

    async def __aiter__(self):
        length = 0
        async for chunk in self.stream:
            length += len(chunk)
            if length > CATALOG_BYTES:
                raise CallFailure(Failure.TOO_LARGE, "MCP response exceeded its wire limit.")
            yield chunk

    async def aclose(self) -> None:
        await self.stream.aclose()


class BoundedTransport(httpx2.AsyncHTTPTransport):
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await super().handle_async_request(request)
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            await response.aclose()
            raise CallFailure(Failure.PROTOCOL, "Compressed MCP responses are disabled.")
        response.stream = BoundedStream(response.stream)
        return response


@dataclass(frozen=True)
class Discovery:
    tools: list[ToolDefinition]
    resources: list[ResourceDefinition]
    prompts: list[PromptDefinition]


def translate(error: Exception) -> CallFailure:
    if isinstance(error, BaseExceptionGroup):
        failures = [translate(item) for item in error.exceptions if isinstance(item, Exception)]
        return next(
            (item for item in failures if item.category != Failure.PROTOCOL),
            failures[0] if failures else CallFailure(Failure.PROTOCOL, "MCP session failed."),
        )
    if isinstance(error, CallFailure):
        return error
    if isinstance(error, httpx2.ConnectTimeout):
        return CallFailure(Failure.UNAVAILABLE, "MCP server did not accept a connection.")
    if isinstance(error, (TimeoutError, httpx2.TimeoutException)):
        return CallFailure(Failure.TIMEOUT, "MCP request timed out.")
    if isinstance(error, httpx2.HTTPStatusError):
        if error.response.status_code in {401, 403}:
            return CallFailure(Failure.DENIED, "MCP server denied this request.")
        if error.response.status_code >= 500:
            return CallFailure(Failure.UNAVAILABLE, "MCP server is temporarily unavailable.")
    if isinstance(error, (httpx2.ConnectError, httpx2.NetworkError, httpx2.RemoteProtocolError)):
        return CallFailure(Failure.UNAVAILABLE, "MCP server is unreachable.")
    return CallFailure(Failure.PROTOCOL, "MCP protocol or schema validation failed.")


class MCPClient:
    def __init__(self, *, concurrency: int = 4, timeout: float = 5):
        if not 1 <= concurrency <= 12 or not 0.1 <= timeout <= 10:
            raise ValueError("Invalid MCP client budget.")
        self.slots = asyncio.Semaphore(concurrency)
        self.timeout = timeout

    @asynccontextmanager
    async def connect(self, destination: Target, token: str) -> AsyncIterator[Client]:
        validate_url(destination.url)
        limits = httpx2.Limits(max_connections=2, max_keepalive_connections=1)
        async with (
            asyncio.timeout(self.timeout),
            self.slots,
            httpx2.AsyncClient(
                transport=BoundedTransport(limits=limits, trust_env=False),
                headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
                timeout=httpx2.Timeout(self.timeout, connect=min(1.0, self.timeout)),
                follow_redirects=False,
                trust_env=False,
            ) as http,
            Client(
                streamable_http_client(
                    destination.url,
                    http_client=http,
                    max_sse_event_size=CATALOG_BYTES,
                ),
                mode=PROTOCOL,
                cache=None,
                raise_exceptions=True,
            ) as client,
        ):
            if client.protocol_version != PROTOCOL:
                raise CallFailure(Failure.PROTOCOL, "MCP protocol revision is unsupported.")
            yield client

    @staticmethod
    def check_schema(schema: Object) -> None:
        waiting = [(schema, 0)]
        while waiting:
            part, depth = waiting.pop()
            if depth > 20:
                raise CallFailure(Failure.PROTOCOL, "MCP schema nesting exceeds its limit.")
            if isinstance(part, dict):
                if {"$id", "$dynamicRef", "$recursiveRef"} & part.keys():
                    raise CallFailure(
                        Failure.PROTOCOL, "MCP schema contains an unsupported reference."
                    )
                if "$ref" in part and (
                    not isinstance(part["$ref"], str) or not part["$ref"].startswith("#/$defs/")
                ):
                    raise CallFailure(
                        Failure.PROTOCOL, "External MCP schema references are disabled."
                    )
                waiting.extend((item, depth + 1) for item in part.values())
            elif isinstance(part, list):
                waiting.extend((item, depth + 1) for item in part)
        Draft202012Validator.check_schema(schema)

    @staticmethod
    async def tools(client: Client, server: ServerID) -> list[ToolDefinition]:
        response = await client.list_tools(cache_mode="bypass")
        if response.next_cursor or len(response.tools) > 20:
            raise CallFailure(Failure.TOO_LARGE, "MCP tool catalog exceeded its limit.")
        names = {item.name for item in response.tools}
        if names != set(TOOL_NAMES[server]) or len(names) != len(response.tools):
            raise CallFailure(Failure.SCHEMA_CHANGED, "MCP catalog differs from approved tools.")
        definitions = []
        for item in response.tools:
            inputs, outputs = item.input_schema, item.output_schema
            if inputs.get("type") != "object" or not outputs or outputs.get("type") != "object":
                raise CallFailure(Failure.PROTOCOL, "MCP requires typed object schemas.")
            for schema in (inputs, outputs):
                encode(schema, REQUEST_BYTES)
                MCPClient.check_schema(schema)
            definitions.append(
                ToolDefinition(
                    name=item.name,
                    description=(item.description or item.name)[:200],
                    input_schema=inputs,
                    output_schema=outputs,
                    fingerprint=fingerprint(item.name, inputs, outputs),
                    risk=risk(server),
                )
            )
        return definitions

    async def discover(self, server: ServerID, destination: Target, token: str) -> Discovery:
        for attempt in range(2):
            try:
                async with self.connect(destination, token) as client:
                    tools = await self.tools(client, server)
                    resources = (
                        await client.list_resources() if server == ServerID.ANALYTICS else None
                    )
                    prompts = await client.list_prompts() if server == ServerID.ANALYTICS else None
                    if (resources and (resources.next_cursor or len(resources.resources) > 20)) or (
                        prompts and (prompts.next_cursor or len(prompts.prompts) > 20)
                    ):
                        raise CallFailure(Failure.TOO_LARGE, "MCP discovery exceeded its limit.")
                    return Discovery(
                        tools,
                        [
                            ResourceDefinition(name=x.name, uri=str(x.uri), mime_type=x.mime_type)
                            for x in resources.resources
                        ]
                        if resources
                        else [],
                        [
                            PromptDefinition(name=x.name, description=x.description or None)
                            for x in prompts.prompts
                        ]
                        if prompts
                        else [],
                    )
            except Exception as error:
                safe = translate(error)
                if attempt or safe.category not in {Failure.TIMEOUT, Failure.UNAVAILABLE}:
                    raise safe from None
        raise AssertionError("Bounded discovery exited without a result.")

    async def invoke(
        self,
        server: ServerID,
        destination: Target,
        token: str,
        name: str,
        arguments: Object,
        expected: str,
    ) -> ToolOutput:
        try:
            try:
                encode(arguments, REQUEST_BYTES)
            except (ValueError, RecursionError):
                raise CallFailure(
                    Failure.INVALID_INPUT, "Tool arguments exceed their limits."
                ) from None
            async with self.connect(destination, token) as client:
                definition = next(
                    (item for item in await self.tools(client, server) if item.name == name), None
                )
                if definition is None or definition.fingerprint != expected:
                    raise CallFailure(Failure.SCHEMA_CHANGED, "Discover and review the new schema.")
                try:
                    if arguments.keys() - definition.input_schema.get("properties", {}).keys():
                        raise CallFailure(
                            Failure.INVALID_INPUT, "Tool contains unsupported fields."
                        )
                    Draft202012Validator(definition.input_schema).validate(arguments)
                except SchemaViolation:
                    raise CallFailure(
                        Failure.INVALID_INPUT, "Tool arguments failed validation."
                    ) from None
                result = await client.call_tool(name, arguments)
                if result.is_error:
                    marker = getattr(result.content[0], "text", "") if result.content else ""
                    marker = marker.rsplit(" ", 1)[-1].strip()
                    mapping = {
                        "NEXUS_DENIED": (Failure.DENIED, "Tool policy denied this request."),
                        "NEXUS_OUTPUT_LIMIT": (
                            Failure.TOO_LARGE,
                            "Tool output exceeded its limit.",
                        ),
                        "NEXUS_DATE_RANGE": (
                            Failure.INVALID_INPUT,
                            "Use a valid date range up to 366 days.",
                        ),
                        "NEXUS_ZERO_BASELINE": (
                            Failure.TOOL,
                            "Percentage change requires a nonzero baseline.",
                        ),
                        "NEXUS_ZERO_REVENUE": (
                            Failure.TOOL,
                            "Gross margin requires positive revenue.",
                        ),
                        "NEXUS_RECORD_UNAVAILABLE": (
                            Failure.TOOL,
                            "The scoped record is unavailable.",
                        ),
                        "NEXUS_EXTRACTION_FAILED": (
                            Failure.TOOL,
                            "This file could not be extracted.",
                        ),
                        "NEXUS_FILE_UNAVAILABLE": (
                            Failure.TOOL,
                            "The managed file could not be verified.",
                        ),
                        "NEXUS_UNSUPPORTED_FILE": (
                            Failure.TOOL,
                            "Choose the document preview for this format.",
                        ),
                    }
                    kind, message = mapping.get(
                        marker, (Failure.TOOL, "Tool rejected the request or could not run.")
                    )
                    raise CallFailure(kind, message)
                if result.structured_content is None:
                    raise CallFailure(Failure.PROTOCOL, "Tool returned no structured output.")
                encode(result.structured_content, RESULT_BYTES)
                Draft202012Validator(definition.output_schema).validate(result.structured_content)
                return ToolOutput.model_validate(result.structured_content)
        except (ValueError, ValidationError, SchemaError, SchemaViolation) as error:
            if isinstance(error, (ValidationError, SchemaError, SchemaViolation)):
                raise translate(error) from None
            raise CallFailure(Failure.TOO_LARGE, "Tool result exceeded its bounds.") from None
        except Exception as error:
            raise translate(error) from None
