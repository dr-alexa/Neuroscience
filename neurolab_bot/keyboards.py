from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🎨 Тест Струпа", callback_data="menu:stroop")
    b.button(text="🔢 Объём памяти", callback_data="menu:digit")
    b.button(text="🧩 2-back ⭐", callback_data="menu:nback")
    b.button(text="📊 Моя статистика", callback_data="menu:stats")
    b.button(text="😴 Дневник дня", callback_data="menu:log")
    b.button(text="🔬 Эксперименты", callback_data="menu:exp")
    b.button(text="📰 Дайджест", callback_data="menu:digest")
    b.button(text="⭐ Premium", callback_data="menu:premium")
    b.adjust(1, 1, 1, 2, 2, 1)
    return b.as_markup()


def consent_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Согласен делиться анонимно", callback_data="consent:yes")
    b.button(text="🔒 Только для меня", callback_data="consent:no")
    b.adjust(1)
    return b.as_markup()


def confirm_delete_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🗑 Да, удалить всё", callback_data="delete:yes")
    b.button(text="Отмена", callback_data="delete:no")
    b.adjust(1)
    return b.as_markup()


def stats_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📈 График ⭐", callback_data="pr:plot")
    b.button(text="📄 Экспорт CSV ⭐", callback_data="pr:export")
    b.button(text="🔍 Инсайты ⭐", callback_data="pr:insights")
    b.adjust(1)
    return b.as_markup()


def buy_kb(month_price: int, year_price: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=f"30 дней — {month_price} ⭐", callback_data="buy:30")
    b.button(text=f"365 дней — {year_price} ⭐", callback_data="buy:365")
    b.adjust(1)
    return b.as_markup()
