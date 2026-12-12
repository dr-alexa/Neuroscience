import asyncio
import html
import random
import re
import time
from statistics import mean

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from keyboards import main_menu
from models import utcnow
from services import get_or_create_user, global_avg, is_premium, save_run

router = Router()

NOTE = "<i>Время включает задержку сети Telegram, поэтому сравнивайте себя с собой, а не с лабораторными нормами.</i>"


# ───────────────────────── Тест Струпа ─────────────────────────
COLORS = {"красный": "🟥", "синий": "🟦", "зелёный": "🟩", "жёлтый": "🟨"}
NAMES = list(COLORS)
STROOP_TRIALS = 12


class StroopSG(StatesGroup):
    running = State()


def make_trials(n: int = STROOP_TRIALS) -> list[dict]:
    trials = []
    for i in range(n):
        word = random.choice(NAMES)
        color = word if i % 2 == 0 else random.choice([c for c in NAMES if c != word])
        trials.append({"word": word, "color": color})
    random.shuffle(trials)
    return trials


def stroop_kb():
    b = InlineKeyboardBuilder()
    for idx, name in enumerate(NAMES):
        b.button(text=f"{COLORS[name]} {name}", callback_data=f"st:{idx}")
    b.adjust(2)
    return b.as_markup()


async def send_trial(message: Message, state: FSMContext, edit: bool):
    data = await state.get_data()
    i, trials = data["i"], data["trials"]
    t = trials[i]
    text = (
        f"<b>{i + 1}/{len(trials)}</b>\n\n"
        f"Слово: <b>{t['word'].upper()}</b>\n"
        f"Квадрат: {COLORS[t['color']]}\n\n"
        "Какого цвета <b>квадрат</b>?"
    )
    if edit:
        await message.edit_text(text, reply_markup=stroop_kb())
    else:
        await message.answer(text, reply_markup=stroop_kb())
    await state.update_data(t0=time.time())


@router.callback_query(F.data == "menu:stroop")
async def stroop_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(StroopSG.running)
    await state.update_data(trials=make_trials(), i=0, rts=[], started=utcnow().isoformat())
    await call.message.answer(
        "🎨 <b>Тест Струпа</b>\n\nПоявится слово и цветной квадрат. "
        "Нажимайте цвет <b>квадрата</b>, игнорируя слово. Быстро, но без ошибок."
    )
    await send_trial(call.message, state, edit=False)
    await call.answer()


@router.callback_query(StroopSG.running, F.data.startswith("st:"))
async def stroop_answer(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    i, trials = data["i"], data["trials"]
    rt = (time.time() - data["t0"]) * 1000
    trial = trials[i]
    chosen = NAMES[int(call.data.split(":")[1])]
    ok = chosen == trial["color"]
    rts = data["rts"] + [{"rt": rt, "ok": ok, "cong": trial["word"] == trial["color"]}]
    i += 1
    await call.answer("✅" if ok else "❌")

    if i < len(trials):
        await state.update_data(i=i, rts=rts)
        await send_trial(call.message, state, edit=True)
        return

    # финиш
    from datetime import datetime

    started = datetime.fromisoformat(data["started"])
    await state.clear()
    metrics = {"accuracy": 100 * sum(r["ok"] for r in rts) / len(rts)}
    good = [r for r in rts if r["ok"]]
    if good:
        metrics["mean_rt_ms"] = mean(r["rt"] for r in good)
    cong = [r["rt"] for r in good if r["cong"]]
    incong = [r["rt"] for r in good if not r["cong"]]
    if cong and incong:
        metrics["interference_ms"] = mean(incong) - mean(cong)

    user = await get_or_create_user(session, call.from_user)
    exp = await save_run(session, user, "stroop", metrics, started)

    lines = ["🎨 <b>Результат: тест Струпа</b>", f"Точность: <b>{metrics['accuracy']:.0f}%</b>"]
    if "mean_rt_ms" in metrics:
        lines.append(f"Среднее время реакции: <b>{metrics['mean_rt_ms']:.0f} мс</b>")
        avg = await global_avg(session, "stroop", "mean_rt_ms")
        if avg:
            lines.append(f"Среднее по участникам исследования: {avg:.0f} мс")
    if "interference_ms" in metrics:
        lines.append(f"Эффект интерференции: <b>{metrics['interference_ms']:+.0f} мс</b> (чем меньше, тем лучше)")
    if exp:
        lines.append(f"\n🔬 Засчитано в эксперименте «{html.escape(exp.title)}»")
    lines.append("\n" + NOTE)
    await call.message.edit_text("\n".join(lines), reply_markup=main_menu())


# ───────────────────────── Объём цифровой памяти ─────────────────────────
class DigitSG(StatesGroup):
    waiting = State()


MAX_DIGITS = 12


async def digit_round(message: Message, state: FSMContext):
    data = await state.get_data()
    length = data["length"]
    seq = "".join(random.choices("0123456789", k=length))
    await state.update_data(seq=seq)
    msg = await message.answer(f"Запомните:\n\n<b>{' '.join(seq)}</b>")
    await asyncio.sleep(0.8 * length + 1)
    await msg.edit_text(f"Введите {length} цифр, которые вы видели:")
    await state.set_state(DigitSG.waiting)


@router.callback_query(F.data == "menu:digit")
async def digit_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(None)
    await state.update_data(length=3, started=utcnow().isoformat())
    await call.message.answer(
        "🔢 <b>Объём цифровой памяти</b>\n\nЗапоминайте цифры и вводите их по порядку. "
        "С каждым успехом последовательность растёт; тест заканчивается на первой ошибке."
    )
    await call.answer()
    await digit_round(call.message, state)


async def finish_digit(message: Message, state: FSMContext, session: AsyncSession, tg_user, span: int):
    from datetime import datetime

    data = await state.get_data()
    started = datetime.fromisoformat(data["started"])
    await state.clear()
    user = await get_or_create_user(session, tg_user)
    exp = await save_run(session, user, "digit", {"max_span": span}, started)
    text = f"🔢 <b>Результат: объём цифровой памяти</b>\nМаксимум: <b>{span}</b> цифр"
    avg = await global_avg(session, "digit", "max_span")
    if avg:
        text += f"\nСреднее по участникам исследования: {avg:.1f}"
    if exp:
        text += f"\n\n🔬 Засчитано в эксперименте «{html.escape(exp.title)}»"
    await message.answer(text, reply_markup=main_menu())


@router.message(DigitSG.waiting, F.text, ~F.text.startswith("/"))
async def digit_answer(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    guess = re.sub(r"\D", "", message.text)
    length = data["length"]
    if guess == data["seq"]:
        if length >= MAX_DIGITS:
            await finish_digit(message, state, session, message.from_user, length)
            return
        await state.set_state(None)  # игнорируем ввод, пока показывается новая последовательность
        await state.update_data(length=length + 1)
        await message.answer("✅ Верно! Усложняем…")
        await digit_round(message, state)
    else:
        await message.answer(f"❌ Было: <b>{' '.join(data['seq'])}</b>")
        await finish_digit(message, state, session, message.from_user, max(length - 1, 2))


# ───────────────────────── 2-back (Premium) ─────────────────────────
class NBackSG(StatesGroup):
    running = State()


LETTERS = "КМРСТЛБ"
NBACK_N = 2
NBACK_LEN = 16


def make_seq(total: int = NBACK_LEN, n: int = NBACK_N) -> list[str]:
    seq: list[str] = []
    for i in range(total):
        if i >= n and random.random() < 0.35:
            seq.append(seq[i - n])
        else:
            pool = [c for c in LETTERS if i < n or c != seq[i - n]]
            seq.append(random.choice(pool))
    return seq


def nback_kb(i: int):
    b = InlineKeyboardBuilder()
    if i < NBACK_N:
        b.button(text="➡️ Дальше", callback_data="nb:s")
    else:
        b.button(text="✅ Совпадает", callback_data="nb:1")
        b.button(text="❌ Не совпадает", callback_data="nb:0")
    b.adjust(2)
    return b.as_markup()


async def nback_show(message: Message, state: FSMContext, edit: bool):
    data = await state.get_data()
    i, seq = data["i"], data["seq"]
    hint = "Запоминайте…" if i < NBACK_N else f"Эта буква совпадает с буквой {NBACK_N} шага назад?"
    text = f"<b>{i + 1}/{len(seq)}</b>\n\n<b><code>   {seq[i]}   </code></b>\n\n{hint}"
    if edit:
        await message.edit_text(text, reply_markup=nback_kb(i))
    else:
        await message.answer(text, reply_markup=nback_kb(i))


@router.callback_query(F.data == "menu:nback")
async def nback_start(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    if not is_premium(user):
        await call.answer("🔒 Тест 2-back доступен в Premium (меню → ⭐ Premium)", show_alert=True)
        return
    await state.set_state(NBackSG.running)
    await state.update_data(seq=make_seq(), i=0, hits=0, correct=0, fa=0, started=utcnow().isoformat())
    await call.message.answer(
        f"🧩 <b>Тест {NBACK_N}-back</b>\n\nБуквы показываются по одной. Отвечайте, совпадает ли "
        f"текущая буква с буквой {NBACK_N} шага назад. Первые {NBACK_N} буквы просто запомните."
    )
    await nback_show(call.message, state, edit=False)
    await call.answer()


@router.callback_query(NBackSG.running, F.data.startswith("nb:"))
async def nback_answer(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    i, seq = data["i"], data["seq"]
    ans = call.data.split(":")[1]
    correct, fa = data["correct"], data["fa"]
    if i >= NBACK_N and ans in ("0", "1"):
        is_match = seq[i] == seq[i - NBACK_N]
        said_match = ans == "1"
        if is_match == said_match:
            correct += 1
        elif said_match and not is_match:
            fa += 1
    i += 1
    await call.answer()

    if i < len(seq):
        await state.update_data(i=i, correct=correct, fa=fa)
        await nback_show(call.message, state, edit=True)
        return

    from datetime import datetime

    started = datetime.fromisoformat(data["started"])
    await state.clear()
    scored = len(seq) - NBACK_N
    metrics = {"accuracy": 100 * correct / scored, "false_alarms": fa}
    user = await get_or_create_user(session, call.from_user)
    exp = await save_run(session, user, "nback", metrics, started)
    text = (
        f"🧩 <b>Результат: {NBACK_N}-back</b>\n"
        f"Точность: <b>{metrics['accuracy']:.0f}%</b>\nЛожные срабатывания: <b>{fa}</b>"
    )
    avg = await global_avg(session, "nback", "accuracy")
    if avg:
        text += f"\nСредняя точность по участникам исследования: {avg:.0f}%"
    if exp:
        text += f"\n\n🔬 Засчитано в эксперименте «{html.escape(exp.title)}»"
    await call.message.edit_text(text, reply_markup=main_menu())
