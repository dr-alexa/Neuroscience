from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from keyboards import confirm_delete_kb, consent_kb, main_menu
from models import utcnow
from services import delete_user_data, get_or_create_user

router = Router()

WELCOME = (
    "🧠 <b>NeuroLab</b> — лаборатория когнитивных тестов в Telegram.\n\n"
    "Проходите короткие тесты (внимание, память), смотрите свою динамику "
    "и, если захотите, помогайте науке: анонимные результаты попадают в общий датасет.\n\n"
    "⚠️ Это образовательный и исследовательский инструмент, а не медицинский. "
    "Он не ставит диагнозов.\n\n"
)
CONSENT = (
    "<b>Согласие на участие в исследовании.</b>\n"
    "Если согласитесь, ваши результаты тестов (без имени и username) будут учитываться "
    "в общих средних и могут использоваться в исследовательских целях. "
    "Передумать можно в любой момент: /privacy. Удалить все данные: /delete_me."
)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, session: AsyncSession):
    await state.clear()
    user = await get_or_create_user(session, message.from_user)
    if user.consent_at is None:
        await message.answer(WELCOME + CONSENT, reply_markup=consent_kb())
    else:
        await message.answer("Главное меню:", reply_markup=main_menu())


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Главное меню:", reply_markup=main_menu())


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, session: AsyncSession):
    user = await get_or_create_user(session, message.from_user)
    status = "участвуете в исследовании" if user.research_opt_in else "данные видны только вам"
    await message.answer(f"Сейчас: <b>{status}</b>.\n\n" + CONSENT, reply_markup=consent_kb())


@router.callback_query(F.data.startswith("consent:"))
async def on_consent(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    user.research_opt_in = call.data.endswith("yes")
    user.consent_at = utcnow()
    await session.commit()
    await call.message.edit_text("Спасибо! Выбор сохранён.", reply_markup=main_menu())
    await call.answer()


@router.message(Command("delete_me"))
async def cmd_delete(message: Message):
    await message.answer(
        "Удалить все ваши данные (результаты, дневник, платежи, подписку)? Это необратимо.",
        reply_markup=confirm_delete_kb(),
    )


@router.callback_query(F.data.startswith("delete:"))
async def on_delete(call: CallbackQuery, session: AsyncSession):
    if call.data.endswith("yes"):
        user = await get_or_create_user(session, call.from_user)
        await delete_user_data(session, user)
        await call.message.edit_text("Все данные удалены. Чтобы начать заново — /start")
    else:
        await call.message.edit_text("Отменено.", reply_markup=main_menu())
    await call.answer()


@router.callback_query(F.data == "menu:main")
async def back_to_menu(call: CallbackQuery):
    await call.message.answer("Главное меню:", reply_markup=main_menu())
    await call.answer()
