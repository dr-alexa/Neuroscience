import random
from datetime import date, datetime, timedelta
from typing import Optional

import pandas as pd
from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from experiment_catalog import CATALOG
from models import (
    ArticleDelivery,
    DailyLog,
    DigestSetting,
    DigestTopic,
    Experiment,
    ExperimentParticipant,
    Payment,
    Result,
    TestRun,
    User,
    utcnow,
)


async def get_or_create_user(session: AsyncSession, tg_user) -> User:
    res = await session.execute(select(User).where(User.telegram_id == tg_user.id))
    user = res.scalar_one_or_none()
    if user is None:
        user = User(telegram_id=tg_user.id, username=tg_user.username)
        session.add(user)
        await session.commit()
    return user


def is_premium(user: User) -> bool:
    return user.premium_until is not None and user.premium_until > utcnow()


async def grant_premium(session: AsyncSession, user: User, days: int) -> None:
    base = max(utcnow(), user.premium_until or utcnow())
    user.premium_until = base + timedelta(days=days)
    await session.commit()


async def payment_exists(session: AsyncSession, charge_id: str) -> bool:
    res = await session.execute(select(Payment.id).where(Payment.charge_id == charge_id))
    return res.scalar_one_or_none() is not None


async def save_run(
    session: AsyncSession,
    user: User,
    test_type: str,
    metrics: dict[str, float],
    started_at: Optional[datetime] = None,
) -> Optional[Experiment]:
    """Сохраняет прохождение. Если пользователь участвует в активном эксперименте
    по этому тесту, прохождение автоматически засчитывается и возвращается эксперимент."""
    exp = await active_experiment_for(session, user, test_type)
    run = TestRun(
        user_id=user.id,
        test_type=test_type,
        started_at=started_at or utcnow(),
        finished_at=utcnow(),
        experiment_id=exp.id if exp else None,
    )
    session.add(run)
    await session.flush()  # получаем run.id
    session.add_all([Result(run_id=run.id, metric=k, value=float(v)) for k, v in metrics.items()])
    await session.commit()
    return exp


async def global_avg(session: AsyncSession, test_type: str, metric: str) -> Optional[float]:
    """Среднее по всем пользователям, давшим согласие на исследование."""
    q = (
        select(func.avg(Result.value))
        .join(TestRun, Result.run_id == TestRun.id)
        .join(User, TestRun.user_id == User.id)
        .where(
            TestRun.test_type == test_type,
            Result.metric == metric,
            User.research_opt_in.is_(True),
        )
    )
    return (await session.execute(q)).scalar_one_or_none()


async def last_value(session: AsyncSession, user: User, test_type: str, metric: str) -> Optional[float]:
    q = (
        select(Result.value)
        .join(TestRun, Result.run_id == TestRun.id)
        .where(TestRun.user_id == user.id, TestRun.test_type == test_type, Result.metric == metric)
        .order_by(TestRun.finished_at.desc())
        .limit(1)
    )
    return (await session.execute(q)).scalar_one_or_none()


async def results_df(session: AsyncSession, user: User) -> pd.DataFrame:
    q = (
        select(TestRun.finished_at, TestRun.test_type, Result.metric, Result.value)
        .join(Result, Result.run_id == TestRun.id)
        .where(TestRun.user_id == user.id)
        .order_by(TestRun.finished_at)
    )
    rows = [tuple(r) for r in (await session.execute(q)).all()]
    return pd.DataFrame(rows, columns=["finished_at", "test_type", "metric", "value"])


async def logs_df(session: AsyncSession, user: User) -> pd.DataFrame:
    q = (
        select(DailyLog.day, DailyLog.sleep_hours, DailyLog.caffeine_cups, DailyLog.mood)
        .where(DailyLog.user_id == user.id)
        .order_by(DailyLog.day)
    )
    rows = [tuple(r) for r in (await session.execute(q)).all()]
    return pd.DataFrame(rows, columns=["day", "sleep_hours", "caffeine_cups", "mood"])


async def upsert_daily_log(
    session: AsyncSession, user: User, sleep: float, caffeine: int, mood: int
) -> None:
    today = date.today()
    res = await session.execute(
        select(DailyLog).where(DailyLog.user_id == user.id, DailyLog.day == today)
    )
    log = res.scalar_one_or_none()
    if log is None:
        session.add(
            DailyLog(user_id=user.id, day=today, sleep_hours=sleep, caffeine_cups=caffeine, mood=mood)
        )
    else:
        log.sleep_hours, log.caffeine_cups, log.mood = sleep, caffeine, mood
    await session.commit()


async def delete_user_data(session: AsyncSession, user: User) -> None:
    """Полное удаление данных пользователя (право на удаление)."""
    run_ids = select(TestRun.id).where(TestRun.user_id == user.id)
    await session.execute(delete(Result).where(Result.run_id.in_(run_ids)))
    await session.execute(delete(TestRun).where(TestRun.user_id == user.id))
    await session.execute(delete(DailyLog).where(DailyLog.user_id == user.id))
    await session.execute(delete(Payment).where(Payment.user_id == user.id))
    await session.execute(
        delete(ExperimentParticipant).where(ExperimentParticipant.user_id == user.id)
    )
    await session.execute(delete(ArticleDelivery).where(ArticleDelivery.user_id == user.id))
    await session.execute(delete(DigestTopic).where(DigestTopic.user_id == user.id))
    await session.execute(delete(DigestSetting).where(DigestSetting.user_id == user.id))
    await session.execute(delete(User).where(User.id == user.id))
    await session.commit()


# ───────────────────────── Эксперименты ─────────────────────────
TEST_NAMES = {"stroop": "Тест Струпа", "digit": "Объём цифровой памяти", "nback": "2-back"}
EXP_METRICS = {
    "stroop": ("mean_rt_ms", "время реакции, мс"),
    "digit": ("max_span", "объём цифр"),
    "nback": ("accuracy", "точность, %"),
}


async def active_experiment_for(session: AsyncSession, user: User, test_type: str) -> Optional[Experiment]:
    q = (
        select(Experiment, ExperimentParticipant.joined_at)
        .join(ExperimentParticipant, ExperimentParticipant.experiment_id == Experiment.id)
        .where(
            ExperimentParticipant.user_id == user.id,
            Experiment.status == "active",
            Experiment.test_type == test_type,
        )
    )
    now = utcnow()
    for exp, joined in (await session.execute(q)).all():
        if now <= joined + timedelta(days=exp.duration_days):
            return exp
    return None


async def list_experiments(session: AsyncSession, only_active: bool = True) -> list[Experiment]:
    q = select(Experiment).order_by(Experiment.id.desc())
    if only_active:
        q = q.where(Experiment.status == "active")
    return list((await session.execute(q)).scalars().all())


async def get_participation(
    session: AsyncSession, user: User, exp_id: int
) -> Optional[ExperimentParticipant]:
    q = select(ExperimentParticipant).where(
        ExperimentParticipant.user_id == user.id, ExperimentParticipant.experiment_id == exp_id
    )
    return (await session.execute(q)).scalar_one_or_none()


async def user_participations(
    session: AsyncSession, user: User
) -> list[tuple[Experiment, ExperimentParticipant]]:
    q = (
        select(Experiment, ExperimentParticipant)
        .join(ExperimentParticipant, ExperimentParticipant.experiment_id == Experiment.id)
        .where(ExperimentParticipant.user_id == user.id, Experiment.status == "active")
        .order_by(Experiment.id.desc())
    )
    return [(e, p) for e, p in (await session.execute(q)).all()]


async def group_sizes(session: AsyncSession, exp_id: int) -> dict[str, int]:
    q = (
        select(ExperimentParticipant.group, func.count())
        .where(ExperimentParticipant.experiment_id == exp_id)
        .group_by(ExperimentParticipant.group)
    )
    return {g: n for g, n in (await session.execute(q)).all()}


async def join_experiment(session: AsyncSession, user: User, exp: Experiment) -> ExperimentParticipant:
    """Сбалансированная рандомизация: новый участник идёт в меньшую группу, при равенстве — жребий."""
    sizes = await group_sizes(session, exp.id)
    a, b = sizes.get("A", 0), sizes.get("B", 0)
    group = "A" if a < b else "B" if b < a else random.choice(["A", "B"])
    p = ExperimentParticipant(experiment_id=exp.id, user_id=user.id, group=group)
    session.add(p)
    await session.commit()
    return p


async def leave_experiment(session: AsyncSession, user: User, exp_id: int) -> None:
    """Выход из эксперимента: прохождения отвязываются и в анализ не попадают."""
    await session.execute(
        update(TestRun)
        .where(TestRun.user_id == user.id, TestRun.experiment_id == exp_id)
        .values(experiment_id=None)
    )
    await session.execute(
        delete(ExperimentParticipant).where(
            ExperimentParticipant.user_id == user.id, ExperimentParticipant.experiment_id == exp_id
        )
    )
    await session.commit()


async def count_user_runs(session: AsyncSession, user: User, exp_id: int) -> int:
    q = select(func.count()).select_from(TestRun).where(
        TestRun.user_id == user.id, TestRun.experiment_id == exp_id
    )
    return (await session.execute(q)).scalar_one()


async def experiment_df(session: AsyncSession, exp: Experiment) -> pd.DataFrame:
    """Все засчитанные прохождения по основной метрике; участник — только псевдоним pid."""
    metric = EXP_METRICS[exp.test_type][0]
    q = (
        select(
            ExperimentParticipant.id,
            ExperimentParticipant.group,
            TestRun.finished_at,
            Result.value,
        )
        .select_from(TestRun)
        .join(Result, Result.run_id == TestRun.id)
        .join(
            ExperimentParticipant,
            and_(
                ExperimentParticipant.experiment_id == TestRun.experiment_id,
                ExperimentParticipant.user_id == TestRun.user_id,
            ),
        )
        .where(TestRun.experiment_id == exp.id, Result.metric == metric)
        .order_by(TestRun.finished_at)
    )
    rows = [tuple(r) for r in (await session.execute(q)).all()]
    return pd.DataFrame(rows, columns=["pid", "group", "finished_at", "value"])


async def seed_experiments(session: AsyncSession) -> int:
    """Добавляет готовые эксперименты из каталога (по названию, повторно не создаёт)."""
    existing = set((await session.execute(select(Experiment.title))).scalars())
    added = 0
    for spec in CATALOG:
        if spec.title in existing:
            continue
        session.add(
            Experiment(
                title=spec.title,
                description=spec.description,
                hypothesis=spec.hypothesis,
                test_type=spec.test_type,
                duration_days=spec.duration_days,
                instruction_a=spec.instruction_a,
                instruction_b=spec.instruction_b,
            )
        )
        added += 1
    if added:
        await session.commit()
    return added
