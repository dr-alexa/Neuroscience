import asyncio
import logging
from datetime import timedelta
from typing import Optional

import aiohttp
from aiogram import Bot
from aiogram.types import LinkPreviewOptions
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import DIGEST_FIRST_COUNT, DIGEST_WEEKLY_FREE, DIGEST_WEEKLY_PREMIUM
from digest_utils import GENERAL, TOPICS, format_digest, interleave
from models import (
    Article,
    ArticleDelivery,
    ArticleTopic,
    DigestSetting,
    DigestTopic,
    User,
    utcnow,
)
from pubmed import fetch_summaries, search_pmids
from services import is_premium

log = logging.getLogger(__name__)

FIRST_COUNT = DIGEST_FIRST_COUNT
FREE_LIMIT = DIGEST_WEEKLY_FREE
PREMIUM_LIMIT = DIGEST_WEEKLY_PREMIUM
REFRESH_EVERY = timedelta(hours=12)
_last_refresh: dict[str, object] = {}  # topic_key -> время последнего успешного обновления


# ───────── настройки пользователя ─────────
async def get_setting(session: AsyncSession, user: User) -> Optional[DigestSetting]:
    return await session.get(DigestSetting, user.id)


async def set_subscription(session: AsyncSession, user: User, enabled: bool) -> None:
    st = await get_setting(session, user)
    if st is None:
        session.add(DigestSetting(user_id=user.id, enabled=enabled))
    else:
        st.enabled = enabled
    await session.commit()


async def set_weekday(session: AsyncSession, user: User, weekday: int) -> None:
    st = await get_setting(session, user)
    if st is None:
        # смена дня не должна молча подписывать пользователя
        session.add(DigestSetting(user_id=user.id, enabled=False, weekday=weekday))
    else:
        st.weekday = weekday
    await session.commit()


async def user_topics(session: AsyncSession, user: User) -> list[str]:
    q = select(DigestTopic.topic_key).where(DigestTopic.user_id == user.id)
    return [k for k in (await session.execute(q)).scalars() if k in TOPICS and k != GENERAL]


async def toggle_topic(session: AsyncSession, user: User, key: str) -> bool:
    q = select(DigestTopic).where(DigestTopic.user_id == user.id, DigestTopic.topic_key == key)
    row = (await session.execute(q)).scalar_one_or_none()
    if row:
        await session.delete(row)
        await session.commit()
        return False
    session.add(DigestTopic(user_id=user.id, topic_key=key))
    await session.commit()
    return True


# ───────── сбор статей ─────────
async def refresh_topic(session: AsyncSession, http: aiohttp.ClientSession, key: str) -> None:
    """Подтягивает свежие статьи по теме из PubMed (не чаще раза в 12 часов на тему)."""
    now = utcnow()
    last = _last_refresh.get(key)
    if last and now - last < REFRESH_EVERY:
        return
    try:
        # сначала вся сетевая часть, чтобы при сбое нечего было откатывать в БД
        pmids = await search_pmids(http, TOPICS[key].query)
        if not pmids:
            return
        known_q = select(Article).where(Article.pmid.in_(pmids))
        known = {a.pmid: a for a in (await session.execute(known_q)).scalars()}
        missing = [p for p in pmids if p not in known]
        fresh = await fetch_summaries(http, missing) if missing else []

        for meta in fresh:
            art = Article(**meta)
            session.add(art)
            known[art.pmid] = art
        await session.flush()

        art_ids = [a.id for a in known.values()]
        have_q = select(ArticleTopic.article_id).where(
            ArticleTopic.topic_key == key, ArticleTopic.article_id.in_(art_ids)
        )
        have = set((await session.execute(have_q)).scalars())
        for rank, pmid in enumerate(pmids):
            art = known.get(pmid)
            if art is not None and art.id not in have:
                session.add(ArticleTopic(article_id=art.id, topic_key=key, rank=rank, fetched_at=now))
        await session.commit()
        _last_refresh[key] = now
    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError):
        log.warning("PubMed недоступен для темы %s", key, exc_info=True)
    except Exception:
        log.exception("Ошибка обновления темы %s", key)
        await session.rollback()


async def pick_articles(
    session: AsyncSession, user_id: int, topic_keys: list[str], limit: int
) -> list[tuple[Article, str]]:
    sent = select(ArticleDelivery.article_id).where(ArticleDelivery.user_id == user_id)
    per_topic = []
    for key in topic_keys:
        q = (
            select(Article)
            .join(ArticleTopic, ArticleTopic.article_id == Article.id)
            .where(ArticleTopic.topic_key == key, ~Article.id.in_(sent))
            .order_by(ArticleTopic.fetched_at.desc(), ArticleTopic.rank.asc())
            .limit(limit)
        )
        per_topic.append([(a, key) for a in (await session.execute(q)).scalars()])
    return interleave(per_topic, limit, key=lambda pair: pair[0].id)


async def send_digest(bot: Bot, session: AsyncSession, user: User, limit: Optional[int] = None) -> int:
    """Отправляет пользователю дайджест. Возвращает число отправленных статей (0 — нечего слать)."""
    # забираем всё нужное из user заранее: после rollback объект может быть «просрочен»
    user_id, chat_id = user.id, user.telegram_id
    premium = is_premium(user)
    topics = await user_topics(session, user) if premium else []
    keys = topics or [GENERAL]
    if limit is None:
        limit = PREMIUM_LIMIT if premium else FREE_LIMIT

    async with aiohttp.ClientSession() as http:
        for key in keys:
            await refresh_topic(session, http, key)

    items = await pick_articles(session, user_id, keys, limit)
    if not items:
        return 0
    await bot.send_message(
        chat_id,
        format_digest(items),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    session.add_all([ArticleDelivery(user_id=user_id, article_id=a.id) for a, _ in items])
    await session.commit()
    return len(items)


async def has_deliveries(session: AsyncSession, user_id: int) -> bool:
    q = select(ArticleDelivery.id).where(ArticleDelivery.user_id == user_id).limit(1)
    return (await session.execute(q)).first() is not None


async def mark_sent_today(session: AsyncSession, user_id: int) -> None:
    """Чтобы в тот же понедельник, когда человек подписался, не пришла вторая порция."""
    st = await session.get(DigestSetting, user_id)
    if st is not None:
        st.last_sent_on = utcnow().date()
        await session.commit()
