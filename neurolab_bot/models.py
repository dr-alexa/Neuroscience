from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Наивное UTC-время (одинаково работает в SQLite и PostgreSQL)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Согласие на участие в исследовании (анонимные агрегированные данные)
    consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    research_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    premium_until: Mapped[Optional[datetime]] = mapped_column(DateTime)


class TestRun(Base):
    """Одно прохождение теста."""

    __tablename__ = "test_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    test_type: Mapped[str] = mapped_column(String(32), index=True)  # stroop / digit / nback
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    # если прохождение засчитано в эксперименте
    experiment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("experiments.id"), index=True)


class Result(Base):
    """Метрики прохождения: одна строка = одна метрика."""

    __tablename__ = "results"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("test_runs.id"), index=True)
    metric: Mapped[str] = mapped_column(String(32), index=True)
    value: Mapped[float] = mapped_column(Float)


class DailyLog(Base):
    """Дневник: сон, кофеин, настроение (для поиска корреляций)."""

    __tablename__ = "daily_logs"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_user_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    sleep_hours: Mapped[float] = mapped_column(Float)
    caffeine_cups: Mapped[int] = mapped_column(Integer)
    mood: Mapped[int] = mapped_column(Integer)  # 1..5


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    charge_id: Mapped[str] = mapped_column(String(128), unique=True)
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(8))
    item: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Experiment(Base):
    """Эксперимент: две группы (A — контроль, B — вмешательство), один тест, одна метрика."""

    __tablename__ = "experiments"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    hypothesis: Mapped[str] = mapped_column(String(500))
    test_type: Mapped[str] = mapped_column(String(32))  # stroop / digit / nback
    duration_days: Mapped[int] = mapped_column(Integer)  # окно участия, считается от вступления
    instruction_a: Mapped[str] = mapped_column(Text)
    instruction_b: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active / closed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ExperimentParticipant(Base):
    __tablename__ = "experiment_participants"
    __table_args__ = (UniqueConstraint("experiment_id", "user_id", name="uq_exp_user"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # псевдоним участника в выгрузках
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    group: Mapped[str] = mapped_column(String(1))  # "A" или "B"
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DigestSetting(Base):
    __tablename__ = "digest_settings"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    weekday: Mapped[int] = mapped_column(Integer, default=0)  # 0 = понедельник (Premium может менять)
    last_sent_on: Mapped[Optional[date]] = mapped_column(Date)


class DigestTopic(Base):
    """Выбранные темы (используются только при активном Premium)."""

    __tablename__ = "digest_topics"
    __table_args__ = (UniqueConstraint("user_id", "topic_key", name="uq_user_topic"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_key: Mapped[str] = mapped_column(String(32))


class Article(Base):
    """Метаданные статьи PubMed (без абстрактов: только заголовок, авторы, журнал, ссылка по PMID)."""

    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    pmid: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    title: Mapped[str] = mapped_column(Text)
    authors: Mapped[str] = mapped_column(String(300), default="")
    journal: Mapped[str] = mapped_column(String(255), default="")
    pub_date: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ArticleTopic(Base):
    """Какие темы нашли эту статью (одна статья может относиться к нескольким темам)."""

    __tablename__ = "article_topics"
    __table_args__ = (UniqueConstraint("article_id", "topic_key", name="uq_article_topic"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), index=True)
    topic_key: Mapped[str] = mapped_column(String(32), index=True)
    rank: Mapped[int] = mapped_column(Integer)  # позиция в выдаче PubMed (0 = самая релевантная)
    fetched_at: Mapped[datetime] = mapped_column(DateTime)


class ArticleDelivery(Base):
    """Что уже отправлено пользователю, чтобы не повторяться."""

    __tablename__ = "article_deliveries"
    __table_args__ = (UniqueConstraint("user_id", "article_id", name="uq_user_article"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), index=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
