import os
import re
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import jwt
from pydantic import BaseModel, ConfigDict, Field

VERSION = "1.0"
Peer = Literal["supervisor", "research", "analytics", "operations"]
PEERS: tuple[Peer, ...] = ("supervisor", "research", "analytics", "operations")
ISSUER = "urn:agent-nexus:langgraph"


class Grant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    run: UUID
    organization: UUID
    workspace: UUID
    worker: UUID
    attempt: int = Field(ge=1, le=4)
    peer: Peer


def key_from_env() -> str:
    key = os.getenv("NEXUS_A2A_KEY", "")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Configure a distinct 32-byte hex A2A service key.")
    return key


def base_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "http"
        or url.hostname != "127.0.0.1"
        or not url.port
        or url.port < 1024
        or value != f"http://127.0.0.1:{url.port}"
    ):
        raise ValueError("A2A requires an exact numeric loopback origin.")
    return value


def issue(grant: Grant, key: str, now: int) -> str:
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": grant.peer,
            "iat": now,
            "exp": now + 20,
            "scope": grant.model_dump(mode="json"),
        },
        key,
        algorithm="HS256",
    )


def verify(token: str, peer: Peer, key: str) -> Grant:
    claims = jwt.decode(
        token,
        key,
        algorithms=["HS256"],
        audience=peer,
        issuer=ISSUER,
        options={"require": ["iss", "aud", "iat", "exp", "scope"]},
    )
    grant = Grant.model_validate(claims["scope"])
    if grant.peer != peer or not 0 < claims["exp"] - claims["iat"] <= 20:
        raise ValueError("Invalid A2A grant.")
    return grant
