import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.database import Base
from app.main import create_app
from tests.provider import local_provider


@pytest.fixture
def compatible_server():
    with local_provider() as server:
        yield server


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def app(tmp_path, request):
    app = create_app(Settings(code_root=tmp_path / "code", deepseek_api_key=None))
    async with app.router.lifespan_context(app):
        if getattr(request, "param", None) == "mysql":
            # Each request commits a savepoint. Roll back the outer test transaction.
            async with app.state.engine.connect() as conn:
                transaction = await conn.begin()
                app.state.sessions = async_sessionmaker(
                    conn,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
                try:
                    yield app
                finally:
                    await transaction.rollback()
        else:
            url = "sqlite+aiosqlite://"
            if getattr(request, "param", None) == "disk":
                url += "/" + (tmp_path / "parallel.db").as_posix()
            engine = create_async_engine(url)
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all)
                app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
                yield app
            finally:
                await engine.dispose()


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app), base_url="http://test/api/"
    ) as c:
        yield c
