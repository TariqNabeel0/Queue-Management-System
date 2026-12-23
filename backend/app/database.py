from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker


class Database:
    def __init__(self, url: str):
        options = dict(pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 3})
        self.engine = create_engine(url, **options)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        self.background_engine = create_async_engine(url, **options)
        self.background_sessions = async_sessionmaker(self.background_engine, expire_on_commit=False)

    async def close(self) -> None:
        await self.background_engine.dispose()
        self.engine.dispose()


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.database.sessions() as session:
        yield session

