from typing import Annotated

from fastapi import Depends, HTTPException, Request

from shared.database.connection import Database


async def get_database(request: Request) -> Database:
    database = request.app.state.database
    if database is None:
        raise HTTPException(status_code=503)
    return database


GatewayDatabase = Annotated[Database, Depends(get_database)]
