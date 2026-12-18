"""Export the authenticated gateway's schema without starting a database or the gateway."""

import json
import sys
from pathlib import Path
from secrets import token_hex

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.gateway.main import create_app  # noqa: E402
from shared.config.settings import Settings  # noqa: E402

settings = Settings(
    database_mode="postgresql",
    database_url="postgresql+asyncpg://nexus_app:unused@127.0.0.1:9/schema_only",
    auth_enabled=True,
    auth_signing_key=token_hex(32),
    cors_allowed_origins=("https://localhost:3000",),
    _env_file=None,
)
schema = create_app(settings).openapi()
(ROOT / "apps" / "frontend" / ".openapi.json").write_text(
    json.dumps(schema, indent=2) + "\n", encoding="utf-8"
)
