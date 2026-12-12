from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from keyboards import main_menu
from services import get_or_create_user, upsert_daily_log

router = Router()


class LogSG(StatesGroup):
    sleep = State()
    caffeine = State()
    mood = State()


async def begin(message: Message, state: FSMContext):
    await state.set_state(LogSG.sleep)
    await message.answer("😴 Сколько часов вы спали этой ночью? (например, 7.5)")


@router.message(Command("log"))
async def cmd_log(message: Message, state: FSMContext):
    await begin(message, state)


@router.callback_query(F.data == "menu:log")
async def cb_log(call: CallbackQuery, state: FSMContext):
    await begin(call.message, state)
    await call.answer()


@router.message(LogSG.sleep, F.text, ~F.text.startswith("/"))
async def got_sleep(message: Message, state: FSMContext):
    try:
        hours = float(message.text.replace(",", "."))
        assert 0 <= hours <= 24
    except (ValueError, AssertionError):
        await message.answer("Введите число от 0 до 24, например 7.5")
        return
    await state.update_data(sleep=hours)
    await state.set_state(LogSG.caffeine)
    await message.answer("☕ Сколько порций кофеина (кофе, чай, энергетик) сегодня?")


@router.message(LogSG.caffeine, F.text, ~F.text.startswith("/"))
async def got_caffeine(message: Message, state: FSMContext):
    if not message.text.isdigit() or int(message.text) > 20:
        await message.answer("Введите целое число от 0 до 20")
        return
    await state.update_data(caffeine=int(message.text))
    await state.set_state(LogSG.mood)
    await message.answer("🙂 Настроение от 1 (плохое) до 5 (отличное)?")


@router.message(LogSG.mood, F.text, ~F.text.startswith("/"))
async def got_mood(message: Message, state: FSMContext, session: AsyncSession):
    if message.text not in {"1", "2", "3", "4", "5"}:
        await message.answer("Введите число от 1 до 5")
        return
    data = await state.get_data()
    user = await get_or_create_user(session, message.from_user)
    await upsert_daily_log(session, user, data["sleep"], data["caffeine"], int(message.text))
    await state.clear()
    await message.answer(
        "Записано ✅ Через неделю-две ежедневных тестов и записей в Premium "
        "появятся инсайты о связи сна и реакции.",
        reply_markup=main_menu(),
    )
