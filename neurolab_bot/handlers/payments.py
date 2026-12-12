from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery
from sqlalchemy.ext.asyncio import AsyncSession

from config import PRICE_MONTH_STARS, PRICE_YEAR_STARS
from keyboards import buy_kb, main_menu
from models import Payment
from services import get_or_create_user, grant_premium, is_premium, payment_exists

router = Router()

PLANS = {
    30: ("Premium на 30 дней", PRICE_MONTH_STARS),
    365: ("Premium на 365 дней", PRICE_YEAR_STARS),
}

PITCH = (
    "⭐ <b>NeuroLab Premium</b>\n\n"
    "• тест 2-back (рабочая память)\n"
    "• графики динамики\n"
    "• экспорт данных в CSV\n"
    "• инсайты: связь сна, кофеина и настроения с реакцией\n\n"
    "Оплата в Telegram Stars."
)


async def show_premium(message: Message, tg_user, session: AsyncSession):
    user = await get_or_create_user(session, tg_user)
    status = ""
    if is_premium(user):
        status = f"✅ Premium активен до {user.premium_until:%d.%m.%Y}\n\n"
    await message.answer(status + PITCH, reply_markup=buy_kb(PRICE_MONTH_STARS, PRICE_YEAR_STARS))


@router.message(Command("premium"))
async def cmd_premium(message: Message, session: AsyncSession):
    await show_premium(message, message.from_user, session)


@router.callback_query(F.data == "menu:premium")
async def cb_premium(call: CallbackQuery, session: AsyncSession):
    await show_premium(call.message, call.from_user, session)
    await call.answer()


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy(call: CallbackQuery):
    days = int(call.data.split(":")[1])
    if days not in PLANS:
        await call.answer("Неизвестный тариф", show_alert=True)
        return
    title, price = PLANS[days]
    await call.message.answer_invoice(
        title=title,
        description="Доступ к Premium-функциям NeuroLab",
        payload=f"premium:{days}",
        provider_token="",  # для Telegram Stars токен не нужен
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=price)],
    )
    await call.answer()


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def on_paid(message: Message, session: AsyncSession):
    pay = message.successful_payment
    user = await get_or_create_user(session, message.from_user)
    if await payment_exists(session, pay.telegram_payment_charge_id):
        return  # защита от повторной обработки
    days = int(pay.invoice_payload.split(":")[1])
    session.add(
        Payment(
            user_id=user.id,
            charge_id=pay.telegram_payment_charge_id,
            amount=pay.total_amount,
            currency=pay.currency,
            item=pay.invoice_payload,
        )
    )
    await grant_premium(session, user, days)  # внутри делает commit
    await message.answer(
        f"🎉 Спасибо! Premium активен до {user.premium_until:%d.%m.%Y}.",
        reply_markup=main_menu(),
    )
