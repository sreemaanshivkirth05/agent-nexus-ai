import argparse
import asyncio
import logging
import os
import sys

import uvicorn

from services.mcp_runtime.server import DatabaseReader, create_server, http_app
from shared.mcp.contracts import ServerID


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an approved first-party MCP server.")
    parser.add_argument("server", type=ServerID, choices=list(ServerID))
    parser.add_argument("--port", type=int, default=8111)
    parser.add_argument("--stdio-discovery", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    if args.stdio_discovery:
        if args.server != ServerID.ANALYTICS:
            parser.error("Stdio development discovery is restricted to the analytics catalog.")

        async def deny(*_):
            raise PermissionError

        create_server(args.server, deny).run(transport="stdio")
        return
    key = os.environ.get(f"NEXUS_MCP_{args.server.value.upper()}_KEY", "")
    worker_key = (
        os.getenv("NEXUS_MCP_ANALYTICS_WORKER_KEY") if args.server == ServerID.ANALYTICS else None
    )
    if (
        len(key) < 32
        or not 1024 <= args.port <= 65535
        or (worker_key is not None and (len(worker_key) < 32 or worker_key == key))
    ):
        parser.error("Configure an internal server key and a valid loopback port.")
    try:
        reader = DatabaseReader(os.environ["NEXUS_MCP_READER_DATABASE_URL"])
        server = uvicorn.Server(
            uvicorn.Config(
                http_app(args.server, key, args.port, reader, worker_key=worker_key),
                host="127.0.0.1",
                port=args.port,
                proxy_headers=False,
                access_log=False,
                log_level="critical",
                limit_concurrency=12,
            )
        )
        asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
    except (KeyError, ValueError, OSError):
        print(
            "Could not start the local MCP server. Check its local configuration.", file=sys.stderr
        )
        raise SystemExit(1) from None
    if not server.started:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
