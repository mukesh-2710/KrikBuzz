"""Async SQLAlchemy engine, session factory, and relational models."""
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import get_database_url

now_utc = lambda: datetime.now(timezone.utc)

engine = create_async_engine(get_database_url(), pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))
    pw: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(10), default="fan")


class Ball(Base):
    __tablename__ = "balls"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[str] = mapped_column(String(40))
    seq: Mapped[int] = mapped_column(Integer)
    innings: Mapped[int] = mapped_column(Integer)
    over_number: Mapped[int] = mapped_column(Integer)
    ball_in_over: Mapped[int] = mapped_column(Integer)  # legal balls bowled in the over after this delivery
    batter: Mapped[str] = mapped_column(String(60))
    bowler: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(10))  # ok|wd|nb|bye|lb
    bat_runs: Mapped[int] = mapped_column(Integer)
    extras: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    wicket: Mapped[bool] = mapped_column(Boolean)
    legal: Mapped[bool] = mapped_column(Boolean)
    commentary: Mapped[str | None] = mapped_column(String(300), nullable=True)

    __table_args__ = (
        UniqueConstraint("match_id", "seq"),
        Index("ix_balls_over", "match_id", "innings", "over_number"),
    )


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[int] = mapped_column(Integer)
    innings: Mapped[int] = mapped_column(Integer)
    over_number: Mapped[int] = mapped_column(Integer)
    bucket: Mapped[str] = mapped_column(String(5))
    points: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("match_id", "user_id", "innings", "over_number"),
        Index("ix_pred_lookup", "match_id", "innings", "over_number"),
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    __table_args__ = (Index("ix_chat", "match_id", "created_at"),)


class InningsSummary(Base):
    __tablename__ = "innings_summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[str] = mapped_column(String(40))
    innings: Mapped[int] = mapped_column(Integer)
    score_text: Mapped[str] = mapped_column(String(80))
    highlights_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    __table_args__ = (UniqueConstraint("match_id", "innings"),)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    endpoint: Mapped[str] = mapped_column(String(500), unique=True)
    subscription_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


async def get_db():
    async with SessionLocal() as session:
        yield session
