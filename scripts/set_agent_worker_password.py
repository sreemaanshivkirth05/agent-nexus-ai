"""Set the isolated worker's password using the local migration administrator."""

import os
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql


def main() -> None:
    password = os.environ["NEXUS_AGENT_WORKER_PASSWORD"]
    url = urlsplit(os.environ["NEXUS_MIGRATION_DATABASE_URL"])
    if (
        len(password) < 24
        or url.scheme != "postgresql+psycopg"
        or url.hostname not in {"127.0.0.1", "::1", "localhost"}
        or url.username != "nexus_migrator"
        or not url.password
        or not url.path.strip("/")
        or url.query
        or url.fragment
    ):
        raise ValueError
    with psycopg.connect(
        host=url.hostname,
        port=url.port or 5432,
        dbname=unquote(url.path.lstrip("/")),
        user=url.username,
        password=unquote(url.password),
        connect_timeout=3,
    ) as connection:
        connection.execute("SET LOCAL log_statement='none'")
        connection.execute("SET LOCAL log_min_error_statement='panic'")
        connection.execute("SET LOCAL password_encryption='scram-sha-256'")
        connection.execute(
            sql.SQL("ALTER ROLE nexus_agent_worker PASSWORD {}").format(sql.Literal(password))
        )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, psycopg.Error):
        raise SystemExit(
            "Could not configure the worker role in the local migration database."
        ) from None
