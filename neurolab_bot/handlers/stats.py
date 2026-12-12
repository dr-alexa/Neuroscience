from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from analytics import build_plot, sleep_insights
from keyboards import stats_kb
from services import (
    get_or_create_user,
    global_avg,
    is_premium,
    last_value,
    logs_df,
    results_df,
)

router = Router()

METRICS = [
    ("stroop", "mean_rt_ms", "Струп: время реакции", "мс", 0),
    ("stroop", "accuracy", "Струп: точность", "%", 0),
    ("stroop", "interference_ms", "Струп: интерференция", "мс", 0),
    ("digit", "max_span", "Объём цифр", "", 0),
    ("nback", "accuracy", "2-back: точность", "%", 0),
]

PAYWALL = "🔒 Это функция Premium. Оформить: /premium"


async def stats_text(session: AsyncSession, user) -> str:
    lines = ["📊 <b>Ваша статистика</b> (последний результат / среднее по участникам)\n"]
    any_data = False
    for test, metric, title, unit, _ in METRICS:
        mine = await last_value(session, user, test, metric)
        if mine is None:
            continue
        any_data = True
        avg = await global_avg(session, test, metric)
        avg_txt = f" / {avg:.0f}{unit}" if avg is not None else ""
        lines.append(f"• {title}: <b>{mine:.0f}{unit}</b>{avg_txt}")
    if not any_data:
        return "Пока нет данных. Пройдите хотя бы один тест из меню (/menu)."
    return "\n".join(lines)


async def show_stats(message: Message, tg_user, session: AsyncSession):
    user = await get_or_create_user(session, tg_user)
    await message.answer(await stats_text(session, user), reply_markup=stats_kb())


@router.message(Command("stats"))
async def cmd_stats(message: Message, session: AsyncSession):
    await show_stats(message, message.from_user, session)


@router.callback_query(F.data == "menu:stats")
async def cb_stats(call: CallbackQuery, session: AsyncSession):
    await show_stats(call.message, call.from_user, session)
    await call.answer()


# ───────── Premium-функции ─────────
async def do_plot(message: Message, tg_user, session: AsyncSession):
    user = await get_or_create_user(session, tg_user)
    if not is_premium(user):
        await message.answer(PAYWALL)
        return
    df = await results_df(session, user)
    png = build_plot(df) if not df.empty else None
    if png is None:
        await message.answer("Для графика нужно минимум 2 прохождения одного теста.")
        return
    await message.answer_photo(BufferedInputFile(png, "dynamics.png"), caption="📈 Ваша динамика")


async def do_export(message: Message, tg_user, session: AsyncSession):
    user = await get_or_create_user(session, tg_user)
    if not is_premium(user):
        await message.answer(PAYWALL)
        return
    df = await results_df(session, user)
    logs = await logs_df(session, user)
    if df.empty:
        await message.answer("Данных для экспорта пока нет.")
        return
    await message.answer_document(
        BufferedInputFile(df.to_csv(index=False).encode("utf-8-sig"), "neurolab_results.csv")
    )
    if not logs.empty:
        await message.answer_document(
            BufferedInputFile(logs.to_csv(index=False).encode("utf-8-sig"), "neurolab_diary.csv")
        )


def _fmt_corr(name: str, r) -> str:
    if r != r:  # NaN
        return f"• {name}: недостаточно вариативности"
    strength = "слабая" if abs(r) < 0.3 else "умеренная" if abs(r) < 0.6 else "сильная"
    direction = "положительная" if r > 0 else "отрицательная"
    return f"• {name}: r = {r:+.2f} ({strength}, {direction})"


async def do_insights(message: Message, tg_user, session: AsyncSession):
    user = await get_or_create_user(session, tg_user)
    if not is_premium(user):
        await message.answer(PAYWALL)
        return
    res = sleep_insights(await results_df(session, user), await logs_df(session, user))
    if res is None:
        await message.answer(
            "Нужно минимум 5 дней, в которые вы и проходили тест Струпа, и заполняли дневник (/log)."
        )
        return
    await message.answer(
        f"🔍 <b>Связь времени реакции (Струп) с дневником</b>, дней: {res['n']}\n\n"
        + "\n".join(
            [
                _fmt_corr("сон", res["sleep"]),
                _fmt_corr("кофеин", res["caffeine"]),
                _fmt_corr("настроение", res["mood"]),
            ]
        )
        + "\n\n<i>Положительная корреляция = реакция медленнее. Корреляция не доказывает причинность, "
        "а на малой выборке это лишь намёк.</i>"
    )


@router.message(Command("plot"))
async def cmd_plot(message: Message, session: AsyncSession):
    await do_plot(message, message.from_user, session)


@router.message(Command("export"))
async def cmd_export(message: Message, session: AsyncSession):
    await do_export(message, message.from_user, session)


@router.message(Command("insights"))
async def cmd_insights(message: Message, session: AsyncSession):
    await do_insights(message, message.from_user, session)


@router.callback_query(F.data == "pr:plot")
async def cb_plot(call: CallbackQuery, session: AsyncSession):
    await call.answer()
    await do_plot(call.message, call.from_user, session)


@router.callback_query(F.data == "pr:export")
async def cb_export(call: CallbackQuery, session: AsyncSession):
    await call.answer()
    await do_export(call.message, call.from_user, session)


@router.callback_query(F.data == "pr:insights")
async def cb_insights(call: CallbackQuery, session: AsyncSession):
    await call.answer()
    await do_insights(call.message, call.from_user, session)
