from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from config import DIGEST_HOUR_UTC
from digest_service import (
    FIRST_COUNT,
    FREE_LIMIT,
    PREMIUM_LIMIT,
    get_setting,
    has_deliveries,
    mark_sent_today,
    send_digest,
    set_subscription,
    set_weekday,
    toggle_topic,
    user_topics,
)
from digest_utils import GENERAL, TOPICS
from services import get_or_create_user, is_premium

router = Router()

def articles(n: int) -> str:
    """1 статья, 2 статьи, 5 статей."""
    if n % 10 == 1 and n % 100 != 11:
        word = "статья"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        word = "статьи"
    else:
        word = "статей"
    return f"{n} {word}"


WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
WEEKDAYS_FULL = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


async def render(session: AsyncSession, user):
    st = await get_setting(session, user)
    enabled = bool(st and st.enabled)
    premium = is_premium(user)
    topics = set(await user_topics(session, user)) if premium else set()
    weekday = st.weekday if (st and premium) else 0

    lines = [
        "📰 <b>Дайджест статей</b>",
        "Раз в неделю бот присылает ссылки на свежие статьи из PubMed по нейронауке. "
        "Без пересказов: читаете оригиналы сами.\n",
        "Статус: 🔔 включён" if enabled else "Статус: 🔕 выключен",
    ]
    if premium:
        chosen = ", ".join(TOPICS[k].label for k in TOPICS if k in topics) or "не выбраны (пока общий поток)"
        lines.append(
            f"При подписке сразу {articles(FIRST_COUNT)}, затем до {articles(PREMIUM_LIMIT)} в неделю, "
            f"день: {WEEKDAYS_FULL[weekday]} (около {DIGEST_HOUR_UTC}:00 UTC)\n"
            f"Темы: {chosen}"
        )
    else:
        lines.append(
            f"Бесплатно: при подписке сразу {articles(FIRST_COUNT)}, затем {articles(FREE_LIMIT)} "
            "каждый понедельник из общего потока.\n"
            f"В ⭐ Premium: до {articles(PREMIUM_LIMIT)} в неделю, свои темы и день недели."
        )

    b = InlineKeyboardBuilder()
    b.button(text="🔕 Отписаться" if enabled else "🔔 Подписаться", callback_data="dg:off" if enabled else "dg:on")
    b.button(text="📬 Прислать сейчас", callback_data="dg:now")
    rows = [1, 1]
    if premium:
        keys = [k for k in TOPICS if k != GENERAL]
        for key in keys:
            mark = "✅" if key in topics else "☐"
            b.button(text=f"{mark} {TOPICS[key].label}", callback_data=f"dt:{key}")
        rows += [2] * (len(keys) // 2) + ([1] if len(keys) % 2 else [])
        for i, name in enumerate(WEEKDAYS):
            b.button(text=f"•{name}" if i == weekday else name, callback_data=f"dw:{i}")
        rows.append(7)
    else:
        b.button(text="⭐ Premium", callback_data="menu:premium")
        rows.append(1)
    b.adjust(*rows)
    return "\n".join(lines), b.as_markup()


async def update_view(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    text, kb = await render(session, user)
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:  # «message is not modified»
        pass


@router.message(Command("digest"))
async def cmd_digest(message: Message, session: AsyncSession):
    user = await get_or_create_user(session, message.from_user)
    text, kb = await render(session, user)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "menu:digest")
async def cb_digest(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    text, kb = await render(session, user)
    await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.in_({"dg:on", "dg:off"}))
async def cb_subscription(call: CallbackQuery, session: AsyncSession, bot: Bot):
    user = await get_or_create_user(session, call.from_user)
    turning_on = call.data == "dg:on"
    user_id = user.id
    await set_subscription(session, user, turning_on)
    if turning_on and not await has_deliveries(session, user_id):
        # первая подписка: сразу присылаем стартовую подборку, потом по понедельникам
        await call.answer("Подписка включена. Ищу первые статьи…")
        n = await send_digest(bot, session, user, limit=FIRST_COUNT)
        if n:
            await mark_sent_today(session, user_id)
        else:
            await call.message.answer(
                "Первые статьи пока найти не удалось (PubMed недоступен или нет новых). "
                "Попробуйте «📬 Прислать сейчас» чуть позже."
            )
    else:
        await call.answer("Подписка включена" if turning_on else "Подписка выключена")
    await update_view(call, session)


@router.callback_query(F.data.startswith("dt:"))
async def cb_topic(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    key = call.data.split(":", 1)[1]
    if not is_premium(user):
        await call.answer("Выбор тем доступен в Premium", show_alert=True)
        return
    if key not in TOPICS or key == GENERAL:
        await call.answer("Неизвестная тема", show_alert=True)
        return
    await toggle_topic(session, user, key)
    await call.answer()
    await update_view(call, session)


@router.callback_query(F.data.startswith("dw:"))
async def cb_weekday(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    if not is_premium(user):
        await call.answer("Выбор дня доступен в Premium", show_alert=True)
        return
    day = int(call.data.split(":")[1])
    if not 0 <= day <= 6:
        await call.answer()
        return
    await set_weekday(session, user, day)
    await call.answer()
    await update_view(call, session)


@router.callback_query(F.data == "dg:now")
async def cb_now(call: CallbackQuery, session: AsyncSession, bot: Bot):
    await call.answer("Ищу статьи…")
    user = await get_or_create_user(session, call.from_user)
    n = await send_digest(bot, session, user)
    if n == 0:
        await call.message.answer(
            "Новых статей пока нет: вы уже получили всё свежее по этим темам "
            "или PubMed сейчас недоступен. Попробуйте позже."
        )
