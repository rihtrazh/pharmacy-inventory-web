import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


@pytest.fixture(scope="session")
def test_database_url() -> str:
    database_url = os.environ.get("DATABASE_URL")

    if not database_url:
        pytest.fail(
            "DATABASE_URL is not set for tests",
            pytrace=False,
        )

    url = make_url(database_url)

    if (
        url.drivername != "postgresql+asyncpg"
        or url.database != "app_test_db"
        or url.username != "test"
        or url.host not in {"127.0.0.1", "localhost"}
    ):
        pytest.fail(
            "Tests must use the local app_test_db database",
            pytrace=False,
        )

    return database_url


@pytest_asyncio.fixture
async def test_session_factory(
    test_database_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(test_database_url)

    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()

            try:
                yield async_sessionmaker(
                    bind=connection,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def client(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    from app.core.config import settings
    from app.db.session import get_session
    from app.main import app

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    try:
        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url=str(settings.app_origin),
            headers={
                "Origin": str(settings.app_origin).rstrip("/"),
                "X-CSRF-Protection": "1",
            },
        ) as async_client:
            yield async_client
    finally:
        app.dependency_overrides.pop(get_session, None)


@pytest_asyncio.fixture
async def schema_engine(test_database_url):
    # Own schema for real commits, concurrent sessions and upgrades from the old revision.
    schema = "warehouse_test_" + uuid4().hex
    engine = create_async_engine(
        test_database_url, connect_args={"server_settings": {"search_path": schema}}
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()


@pytest.fixture
async def manager(test_session_factory: async_sessionmaker[AsyncSession]):
    from app.users.schemas import Login
    from app.users.service import bootstrap_manager

    async with test_session_factory() as session:
        return await bootstrap_manager(
            session, Login(login="manager", password="test-key"), "Руководитель"
        )


@pytest.fixture
def upgrade():
    def run(connection, revision):
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, revision)

    return run
