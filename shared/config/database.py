from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def postgres_url(value: str, *, username: str, driver: str) -> URL:
    try:
        url = make_url(value)
        if (
            url.drivername != f"postgresql+{driver}"
            or url.username != username
            or not (url.password and url.host and url.database)
            or (url.port is not None and not 1 <= url.port <= 65535)
            or set(url.query) - {"sslmode"}
            or url.query.get("sslmode", "prefer")
            not in {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
        ):
            raise ValueError
        return url
    except (ArgumentError, ValueError):
        raise ValueError(
            f"Expected a postgresql+{driver} URL for {username} with host, database and password."
        ) from None
