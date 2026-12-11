import os

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.exc import OperationalError

from shared.config.database import postgres_url
from shared.database.models import Base


def include_nexus_schema(
    name: str | None, object_type: str, _parent_names: dict[str, str | None]
) -> bool:
    return object_type != "schema" or name == Base.metadata.schema


def run_migrations() -> None:
    if context.is_offline_mode():
        context.configure(
            dialect_name="postgresql",
            target_metadata=Base.metadata,
            literal_binds=True,
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    raw_url = context.config.attributes.get(
        "database_url", os.environ.get("NEXUS_MIGRATION_DATABASE_URL", "")
    )
    url = postgres_url(raw_url, username="nexus_migrator", driver="psycopg")
    engine = create_engine(
        url,
        poolclass=pool.NullPool,
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        try:
            connection = engine.connect()
        except OperationalError:
            raise RuntimeError(
                "Cannot connect using the PostgreSQL migration credentials."
            ) from None
        with connection:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                include_schemas=True,
                include_name=include_nexus_schema,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
