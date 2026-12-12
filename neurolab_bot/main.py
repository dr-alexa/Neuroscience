import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import BOT_TOKEN, DIGEST_HOUR_UTC, PROXY_URL
from db import SessionLocal, init_db
from digest_scheduler import weekly_job
from handlers import digest, experiments, log, payments, start, stats, tests
from middlewares import DbSessionMiddleware
from services import seed_experiments

logger = logging.getLogger("neurolab")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    await init_db()
    async with SessionLocal() as s:
        added = await seed_experiments(s)
    if added:
        logger.info("Добавлено готовых экспериментов: %s", added)

    bot = Bot(
        BOT_TOKEN,
        session=AiohttpSession(proxy=PROXY_URL) if PROXY_URL else None,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # Проверяем токен и связь с Telegram сразу, а не молча «не отвечаем на /start»
    try:
        me = await bot.get_me()
    except TelegramUnauthorizedError:
        logger.error("Telegram отклонил BOT_TOKEN. Проверьте токен в файле .env (без кавычек и пробелов).")
        await bot.session.close()
        return
    except TelegramNetworkError:
        logger.error(
            "Нет соединения с api.telegram.org. Если Telegram у вас работает только через VPN или прокси, "
            "включите VPN для всего компьютера или задайте PROXY_URL в .env."
        )
        await bot.session.close()
        return
    logger.info("Бот запущен: @%s. Откройте https://t.me/%s и отправьте /start", me.username, me.username)

    dp = Dispatcher(storage=MemoryStorage())  # для продакшена: RedisStorage
    dp.update.outer_middleware(DbSessionMiddleware(SessionLocal))

    # start.router первым: /start и /menu сбрасывают любое FSM-состояние
    dp.include_routers(
        start.router,
        tests.router,
        log.router,
        experiments.router,
        digest.router,
        stats.router,
        payments.router,
    )

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        """Любая ошибка в хендлере попадает в консоль, а пользователь не остаётся без ответа."""
        logger.error("Ошибка при обработке обновления", exc_info=event.exception)
        update = event.update
        try:
            if update.message:
                await update.message.answer("⚠️ Что-то пошло не так. Попробуйте ещё раз позже.")
            elif update.callback_query:
                await update.callback_query.answer("⚠️ Что-то пошло не так", show_alert=True)
        except Exception:
            logger.debug("Не удалось уведомить пользователя об ошибке", exc_info=True)
        return True

    # раз в сутки проверяем, кому пора слать дайджест
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(weekly_job, "cron", hour=DIGEST_HOUR_UTC, minute=0, args=[bot])
    scheduler.start()

    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()  # закрываем HTTP-сессию: убирает «Unclosed client session»


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        print("Бот остановлен")
