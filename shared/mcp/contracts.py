"""Platform contracts. Wire-level MCP messages are owned by the official SDK."""

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, StringConstraints

PROTOCOL = "2026-07-28"
REQUEST_BYTES = 16_384
RESULT_BYTES = 65_536
CATALOG_BYTES = 131_072
MAX_UPLOAD = 4 * 1024 * 1024
ToolName = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z_]{1,63}$")]
ShortText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=200)]
HexDigest = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{64}$")]
PageSize = Annotated[int, Field(strict=True, ge=1, le=25)]
PageOffset = Annotated[int, Field(strict=True, ge=0, le=2000)]
Object = dict[str, JsonValue]


def encode(value: JsonValue, limit: int) -> bytes:
    result = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    if len(result) > limit:
        raise ValueError("The payload exceeds the allowed size.")
    return result


def fingerprint(name: str, inputs: Object, outputs: Object) -> str:
    return hashlib.sha256(encode([PROTOCOL, name, inputs, outputs], REQUEST_BYTES)).hexdigest()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1


class ServerID(StrEnum):
    ANALYTICS = "analytics"
    DATABASE = "database"
    DOCUMENT = "document"
    FILESYSTEM = "filesystem"


class Transport(StrEnum):
    STREAMABLE_HTTP = "streamable_http"
    STDIO = "stdio"


class Status(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    STALE = "stale"
    DISABLED = "disabled"
    NOT_CONFIGURED = "not_configured"
    NOT_OBSERVED = "not_observed"
    NOT_IMPLEMENTED = "not_implemented"


class Risk(StrEnum):
    READ_ONLY = "read_only"
    SENSITIVE_READ = "sensitive_read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"
    EXTERNAL_SIDE_EFFECT = "external_side_effect"


class Failure(StrEnum):
    DENIED = "denied"
    INVALID_INPUT = "invalid_input"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    PROTOCOL = "protocol"
    TOOL = "tool"
    SCHEMA_CHANGED = "schema_changed"
    TOO_LARGE = "too_large"
    CANCELLED = "cancelled"
    BUDGET = "budget"


class Scope(Contract):
    organization_id: UUID
    workspace_id: UUID
    actor_id: UUID
    request_id: ShortText
    execution_id: UUID | None = None


class ToolPermission(Contract):
    enabled: bool


class ToolDefinition(Contract):
    name: ToolName
    description: ShortText
    input_schema: Object
    output_schema: Object
    fingerprint: HexDigest
    risk: Risk
    enabled: bool = False


class ServerDefinition(Contract):
    id: ServerID
    name: ShortText
    description: ShortText
    transport: Transport = Transport.STREAMABLE_HTTP
    protocol: Literal["2026-07-28"] = PROTOCOL
    status: Status
    enabled: bool = True
    observed_at: AwareDatetime | None = None
    discovered_at: AwareDatetime | None = None
    tools: list[ToolDefinition] = Field(default_factory=list, max_length=20)


class ToolInput(Contract):
    arguments: Object
    fingerprint: HexDigest


class ToolError(Contract):
    category: Failure
    message: ShortText


class Evidence(Contract):
    source: ShortText
    reference: ShortText


class ToolOutput(Contract):
    data: Object
    evidence: list[Evidence] = Field(default_factory=list, max_length=12)
    warnings: list[ShortText] = Field(default_factory=list, max_length=8)


class Usage(Contract):
    id: UUID
    server: ServerID
    tool: ToolName
    fingerprint: HexDigest | None
    actor_id: UUID
    execution_id: UUID | None = None
    request_id: ShortText
    occurred_at: AwareDatetime
    duration_ms: Annotated[int, Field(ge=0, le=120_000)]
    category: Failure | None = None


class Invocation(Contract):
    usage: Usage
    output: ToolOutput | None = None
    error: ToolError | None = None


class ResourceDefinition(Contract):
    name: ShortText
    uri: ShortText
    mime_type: ShortText | None = None


class PromptDefinition(Contract):
    name: ToolName
    description: ShortText | None = None
