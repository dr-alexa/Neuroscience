from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config import DATABASE_URL
from models import Base

engine = create_async_engine(DATABASE_URL, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    """Создаёт таблицы. Для продакшена лучше подключить Alembic."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
