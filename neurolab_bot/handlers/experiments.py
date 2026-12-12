import html
from datetime import timedelta
from typing import Optional

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from analytics import experiment_stats
from config import ADMIN_IDS
from keyboards import main_menu
from models import Experiment, utcnow
from services import (
    EXP_METRICS,
    TEST_NAMES,
    count_user_runs,
    experiment_df,
    get_or_create_user,
    get_participation,
    group_sizes,
    is_premium,
    join_experiment,
    leave_experiment,
    list_experiments,
    user_participations,
)

router = Router()
ADMIN = F.from_user.id.in_(ADMIN_IDS)
h = html.escape


def instruction(exp: Experiment, group: str) -> str:
    return exp.instruction_a if group == "A" else exp.instruction_b


# ───────────────────────── Участник ─────────────────────────
SAFETY_NOTE = (
    "Участие добровольное. Если задание вам не подходит (самочувствие, противопоказания), "
    "не выполняйте его и выйдите из эксперимента. Это не медицинская рекомендация."
)


def in_window(exp: Experiment, p) -> bool:
    return utcnow() <= p.joined_at + timedelta(days=exp.duration_days)


async def show_experiments(message: Message, tg_user, session: AsyncSession):
    user = await get_or_create_user(session, tg_user)
    mine = await user_participations(session, user)
    mine_ids = {e.id for e, _ in mine}
    running = [(e, p) for e, p in mine if in_window(e, p)]
    finished = [e for e, p in mine if not in_window(e, p)]
    available = [e for e in await list_experiments(session) if e.id not in mine_ids]

    if not running and not finished and not available:
        await message.answer("Сейчас нет активных экспериментов. Загляните позже 🔬", reply_markup=main_menu())
        return

    lines = [
        "🔬 <b>Эксперименты</b>",
        "Участвовать можно в одном эксперименте за раз: так влияние разных вмешательств не смешивается.",
    ]
    b = InlineKeyboardBuilder()
    if running:
        lines.append("\n<b>Вы участвуете:</b>")
        for exp, p in running:
            done = await count_user_runs(session, user, exp.id)
            ends = p.joined_at + timedelta(days=exp.duration_days)
            lines.append(
                f"\n• <b>{h(exp.title)}</b>: группа {p.group}, засчитано прохождений: {done}, "
                f"участие до {ends:%d.%m.%Y}\n  Ваша инструкция: {h(instruction(exp, p.group))}"
            )
            b.button(text=f"▶️ {TEST_NAMES[exp.test_type]}", callback_data=f"menu:{exp.test_type}")
            b.button(text=f"🚪 Выйти: {exp.title[:20]}", callback_data=f"el:{exp.id}")
    if finished:
        lines.append("\n<b>Вы завершили:</b> " + ", ".join(h(e.title) for e in finished))
    if available:
        lines.append(
            "\n<b>Следующий эксперимент можно выбрать после текущего:</b>"
            if running
            else "\n<b>Выберите эксперимент</b> (нажмите, чтобы прочитать условия):"
        )
        for exp in available:
            b.button(text=exp.title[:48], callback_data=f"ex:{exp.id}")
    b.adjust(1)
    await message.answer("\n".join(lines), reply_markup=b.as_markup())


@router.message(Command("experiments"))
async def cmd_experiments(message: Message, session: AsyncSession):
    await show_experiments(message, message.from_user, session)


@router.callback_query(F.data == "menu:exp")
async def cb_experiments(call: CallbackQuery, session: AsyncSession):
    await show_experiments(call.message, call.from_user, session)
    await call.answer()


@router.callback_query(F.data.startswith("ex:"))
async def on_details(call: CallbackQuery, session: AsyncSession):
    exp = await session.get(Experiment, int(call.data.split(":")[1]))
    if exp is None or exp.status != "active":
        await call.answer("Этот эксперимент уже закрыт", show_alert=True)
        return
    b = InlineKeyboardBuilder()
    b.button(text="✅ Участвовать", callback_data=f"ej:{exp.id}")
    b.button(text="◀️ К списку", callback_data="menu:exp")
    b.adjust(1)
    await call.message.answer(
        f"🔬 <b>{h(exp.title)}</b>\n\n{h(exp.description)}\n\n"
        f"Гипотеза: {h(exp.hypothesis)}\n"
        f"Тест: {TEST_NAMES[exp.test_type]}, {exp.duration_days} дн.\n\n"
        "Вас случайно назначат в одну из двух групп. Одной нужно действовать как обычно, "
        "другой выполнять небольшое задание. Какая у вас группа и что делать, бот скажет после вступления.\n\n"
        f"<i>{SAFETY_NOTE}</i>",
        reply_markup=b.as_markup(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("ej:"))
async def on_join(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    if not user.research_opt_in:
        await call.answer("Для участия нужно согласие на исследование: /privacy", show_alert=True)
        return
    exp = await session.get(Experiment, int(call.data.split(":")[1]))
    if exp is None or exp.status != "active":
        await call.answer("Этот эксперимент уже закрыт", show_alert=True)
        return
    if exp.test_type == "nback" and not is_premium(user):
        await call.answer("Для этого эксперимента нужен Premium (тест 2-back)", show_alert=True)
        return
    mine = await user_participations(session, user)
    if any(e.id == exp.id for e, _ in mine):
        await call.answer("Вы уже участвовали в этом эксперименте", show_alert=True)
        return
    if any(in_window(e, p) for e, p in mine):
        await call.answer("Сначала завершите текущий эксперимент или выйдите из него: /experiments", show_alert=True)
        return
    p = await join_experiment(session, user, exp)
    await call.message.answer(
        f"🔬 Вы в эксперименте <b>{h(exp.title)}</b>, группа <b>{p.group}</b>.\n\n"
        f"<b>Ваша инструкция:</b> {h(instruction(exp, p.group))}\n\n"
        f"Проходите «{TEST_NAMES[exp.test_type]}» в течение {exp.duration_days} дн., "
        "лучше ежедневно (хотя бы 5 раз) и в одно и то же время суток. Результаты засчитываются автоматически. "
        "Группа назначена случайно; чтобы не исказить результат, не обсуждайте инструкции с другими участниками.\n\n"
        f"<i>{SAFETY_NOTE}</i>",
        reply_markup=main_menu(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("el:"))
async def on_leave(call: CallbackQuery, session: AsyncSession):
    user = await get_or_create_user(session, call.from_user)
    await leave_experiment(session, user, int(call.data.split(":")[1]))
    await call.message.answer(
        "Вы вышли из эксперимента. Ваши результаты в нём в анализ не попадут.", reply_markup=main_menu()
    )
    await call.answer()


# ───────────────────────── Администратор ─────────────────────────
class NewExpSG(StatesGroup):
    title = State()
    description = State()
    hypothesis = State()
    test = State()
    duration = State()
    instr_a = State()
    instr_b = State()


def _text_ok(message: Message, limit: int) -> bool:
    return bool(message.text) and len(message.text) <= limit


@router.message(Command("exp_new"), ADMIN)
async def exp_new(message: Message, state: FSMContext):
    await state.set_state(NewExpSG.title)
    await message.answer(
        "Новый эксперимент. Группа A — контроль (обычные условия), группа B — вмешательство.\n\n"
        "Название (до 120 символов):"
    )


@router.message(NewExpSG.title, F.text, ~F.text.startswith("/"), ADMIN)
async def exp_title(message: Message, state: FSMContext):
    if not _text_ok(message, 120):
        await message.answer("Слишком длинно, до 120 символов.")
        return
    await state.update_data(title=message.text)
    await state.set_state(NewExpSG.description)
    await message.answer("Краткое описание для участников:")


@router.message(NewExpSG.description, F.text, ~F.text.startswith("/"), ADMIN)
async def exp_description(message: Message, state: FSMContext):
    if not _text_ok(message, 1000):
        await message.answer("Слишком длинно, до 1000 символов.")
        return
    await state.update_data(description=message.text)
    await state.set_state(NewExpSG.hypothesis)
    await message.answer("Гипотеза (до 500 символов), например: «Стакан воды перед тестом ускоряет реакцию»:")


@router.message(NewExpSG.hypothesis, F.text, ~F.text.startswith("/"), ADMIN)
async def exp_hypothesis(message: Message, state: FSMContext):
    if not _text_ok(message, 500):
        await message.answer("Слишком длинно, до 500 символов.")
        return
    await state.update_data(hypothesis=message.text)
    await state.set_state(NewExpSG.test)
    b = InlineKeyboardBuilder()
    for key, name in TEST_NAMES.items():
        b.button(text=f"{name} ({EXP_METRICS[key][1]})", callback_data=f"xt:{key}")
    b.adjust(1)
    await message.answer("Какой тест и какая основная метрика?", reply_markup=b.as_markup())


@router.callback_query(NewExpSG.test, F.data.startswith("xt:"), ADMIN)
async def exp_test(call: CallbackQuery, state: FSMContext):
    await state.update_data(test_type=call.data.split(":")[1])
    await state.set_state(NewExpSG.duration)
    await call.message.answer("Сколько дней участие длится (1–60)?")
    await call.answer()


@router.message(NewExpSG.duration, F.text, ~F.text.startswith("/"), ADMIN)
async def exp_duration(message: Message, state: FSMContext):
    if not message.text.isdigit() or not 1 <= int(message.text) <= 60:
        await message.answer("Введите число от 1 до 60")
        return
    await state.update_data(duration_days=int(message.text))
    await state.set_state(NewExpSG.instr_a)
    await message.answer("Инструкция для группы A (контроль), например: «Пейте как обычно»:")


@router.message(NewExpSG.instr_a, F.text, ~F.text.startswith("/"), ADMIN)
async def exp_instr_a(message: Message, state: FSMContext):
    if not _text_ok(message, 1000):
        await message.answer("Слишком длинно, до 1000 символов.")
        return
    await state.update_data(instruction_a=message.text)
    await state.set_state(NewExpSG.instr_b)
    await message.answer("Инструкция для группы B (вмешательство):")


@router.message(NewExpSG.instr_b, F.text, ~F.text.startswith("/"), ADMIN)
async def exp_instr_b(message: Message, state: FSMContext, session: AsyncSession):
    if not _text_ok(message, 1000):
        await message.answer("Слишком длинно, до 1000 символов.")
        return
    data = await state.get_data()
    await state.clear()
    exp = Experiment(
        title=data["title"],
        description=data["description"],
        hypothesis=data["hypothesis"],
        test_type=data["test_type"],
        duration_days=data["duration_days"],
        instruction_a=data["instruction_a"],
        instruction_b=message.text,
    )
    session.add(exp)
    await session.commit()
    await message.answer(
        f"✅ Эксперимент #{exp.id} «{h(exp.title)}» запущен и виден участникам в /experiments.\n"
        f"Результаты: /exp_results {exp.id}\nЗакрыть набор и сбор: /exp_close {exp.id}"
    )


def _exp_id(command: CommandObject) -> Optional[int]:
    try:
        return int(command.args.strip())
    except (AttributeError, ValueError):
        return None


@router.message(Command("exp_list"), ADMIN)
async def exp_list(message: Message, session: AsyncSession):
    exps = await list_experiments(session, only_active=False)
    if not exps:
        await message.answer("Экспериментов пока нет. Создать: /exp_new")
        return
    lines = []
    for e in exps:
        sizes = await group_sizes(session, e.id)
        lines.append(
            f"#{e.id} [{e.status}] <b>{h(e.title)}</b> — {TEST_NAMES[e.test_type]}, "
            f"A={sizes.get('A', 0)}, B={sizes.get('B', 0)}"
        )
    await message.answer("\n".join(lines))


@router.message(Command("exp_close"), ADMIN)
async def exp_close(message: Message, command: CommandObject, session: AsyncSession):
    exp_id = _exp_id(command)
    exp = await session.get(Experiment, exp_id) if exp_id else None
    if exp is None:
        await message.answer("Использование: /exp_close <id>")
        return
    exp.status = "closed"
    await session.commit()
    await message.answer(f"Эксперимент #{exp.id} закрыт: новые участники и прохождения не засчитываются.")


@router.message(Command("exp_open"), ADMIN)
async def exp_open(message: Message, command: CommandObject, session: AsyncSession):
    exp_id = _exp_id(command)
    exp = await session.get(Experiment, exp_id) if exp_id else None
    if exp is None:
        await message.answer("Использование: /exp_open <id>")
        return
    exp.status = "active"
    await session.commit()
    await message.answer(f"Эксперимент #{exp.id} снова активен.")


def _fmt_group(g: str, st: dict) -> str:
    if st["n"] == 0:
        return f"Группа {g}: участников нет"
    sd = f" ± {st['sd']:.1f}" if st["sd"] is not None else ""
    return f"Группа {g}: n={st['n']}, среднее {st['mean']:.1f}{sd}"


@router.message(Command("exp_results"), ADMIN)
async def exp_results(message: Message, command: CommandObject, session: AsyncSession):
    exp_id = _exp_id(command)
    exp = await session.get(Experiment, exp_id) if exp_id else None
    if exp is None:
        await message.answer("Использование: /exp_results <id>")
        return
    metric_label = EXP_METRICS[exp.test_type][1]
    sizes = await group_sizes(session, exp.id)
    lines = [
        f"🔬 <b>#{exp.id} {h(exp.title)}</b> [{exp.status}]",
        f"Гипотеза: {h(exp.hypothesis)}",
        f"Метрика: {metric_label}",
        f"Записалось: A={sizes.get('A', 0)}, B={sizes.get('B', 0)}",
    ]
    df = await experiment_df(session, exp)
    if df.empty:
        lines.append("\nЗасчитанных прохождений пока нет.")
        await message.answer("\n".join(lines))
        return

    st = experiment_stats(df)
    lines.append("")
    lines.append(_fmt_group("A", st["groups"]["A"]))
    lines.append(_fmt_group("B", st["groups"]["B"]))
    if "diff" in st:
        lines.append(f"\nРазница B − A: <b>{st['diff']:+.1f}</b>")
        if "d" in st:
            lines.append(f"Размер эффекта (d Коэна): {st['d']:+.2f}")
        if "p" in st:
            lines.append(f"t-тест Уэлча: t = {st['t']:.2f}, p = {st['p']:.3f}")
    else:
        lines.append("\nДля сравнения нужно минимум 3 участника с данными в каждой группе.")
    lines.append(
        "\n<i>Анализ предварительный: единица анализа — участник (среднее по его прохождениям), "
        "самоотбор участников, малые выборки и нет предварительной регистрации. "
        "p-значение не доказывает причинность. Сырые данные: /exp_export "
        f"{exp.id}</i>"
    )
    await message.answer("\n".join(lines))


@router.message(Command("exp_export"), ADMIN)
async def exp_export(message: Message, command: CommandObject, session: AsyncSession):
    exp_id = _exp_id(command)
    exp = await session.get(Experiment, exp_id) if exp_id else None
    if exp is None:
        await message.answer("Использование: /exp_export <id>")
        return
    df = await experiment_df(session, exp)
    if df.empty:
        await message.answer("Данных пока нет.")
        return
    await message.answer_document(
        BufferedInputFile(df.to_csv(index=False).encode("utf-8-sig"), f"experiment_{exp.id}.csv"),
        caption="pid — псевдоним участника, Telegram ID в выгрузку не попадает.",
    )
