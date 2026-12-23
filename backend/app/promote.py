"""Grant administrator access to an existing verified local account."""

import argparse
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.database import create_engine
from app.models import User


async def promote(session: AsyncSession, account: str) -> None:
    user = await session.scalar(
        select(User).where(User.user_account == account.lower()).with_for_update()
    )
    if not user or not user.is_active:
        raise SystemExit("没有对应的启用账号")
    if user.user_role != "admin":
        user.user_role = "admin"
        user.token_version += 1


async def main(account: str) -> None:
    engine = create_engine(Settings())
    try:
        async with async_sessionmaker(engine).begin() as session:
            await promote(session, account)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("account")
    asyncio.run(main(parser.parse_args().account))
