import asyncio
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Thread
from time import monotonic, sleep

import uvicorn


@contextmanager
def serve(app_factory) -> Iterator[str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                app_factory(port),
                log_level="critical",
                access_log=False,
                proxy_headers=False,
            )
        )

        def run():
            asyncio.run(server.serve(sockets=[sock]), loop_factory=asyncio.SelectorEventLoop)

        thread = Thread(target=run, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 5
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.02)
            assert server.started, "MCP test server did not start"
            yield f"http://127.0.0.1:{port}/mcp"
        finally:
            server.should_exit = True
            thread.join(7)
            assert not thread.is_alive(), "MCP test server did not stop"
