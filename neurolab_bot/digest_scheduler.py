import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError
from sqlalchemy import select

from db import SessionLocal
from digest_service import send_digest
from models import DigestSetting, User, utcnow
from services import is_premium

log = logging.getLogger(__name__)


async def weekly_job(bot: Bot) -> int:
    """Раз в сутки: рассылает дайджест тем, у кого сегодня «их» день недели.
    Бесплатные пользователи получают по понедельникам, Premium — в выбранный день."""
    today = utcnow().date()
    async with SessionLocal() as session:
        ids = list(
            (await session.execute(select(DigestSetting.user_id).where(DigestSetting.enabled.is_(True)))).scalars()
        )

    sent = 0
    for uid in ids:
        # отдельная сессия на каждого пользователя: сбой у одного не ломает остальных
        async with SessionLocal() as session:
            user = await session.get(User, uid)
            st = await session.get(DigestSetting, uid)
            if user is None or st is None:
                continue
            weekday = st.weekday if is_premium(user) else 0
            if today.weekday() != weekday or st.last_sent_on == today:
                continue
            try:
                n = await send_digest(bot, session, user)
                st = await session.get(DigestSetting, uid)
                st.last_sent_on = today
                await session.commit()
                sent += 1 if n else 0
            except TelegramForbiddenError:  # пользователь заблокировал бота
                st = await session.get(DigestSetting, uid)
                st.enabled = False
                await session.commit()
            except Exception:
                log.exception("Не удалось отправить дайджест пользователю %s", uid)
        await asyncio.sleep(0.1)  # не упираемся в лимиты Telegram
    log.info("Дайджест: отправлено %s", sent)
    return sent
