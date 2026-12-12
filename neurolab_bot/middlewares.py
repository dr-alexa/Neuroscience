from aiogram import BaseMiddleware


class DbSessionMiddleware(BaseMiddleware):
    """Кладёт AsyncSession в аргумент `session` каждого хендлера."""

    def __init__(self, sessionmaker):
        self.sessionmaker = sessionmaker

    async def __call__(self, handler, event, data):
        async with self.sessionmaker() as session:
            data["session"] = session
            return await handler(event, data)
