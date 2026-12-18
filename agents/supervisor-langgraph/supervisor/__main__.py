import asyncio
import os
import sys


def main() -> None:
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"):
        os.environ[name] = "false"
    from supervisor.worker import run_worker

    try:
        asyncio.run(run_worker("--once" in sys.argv[1:]), loop_factory=asyncio.SelectorEventLoop)
    except KeyboardInterrupt:
        print("Worker stopped; unfinished leases can be recovered.", flush=True)
    except Exception:
        print(
            "Worker stopped. Check its local PostgreSQL and provider configuration.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
