import base64
import enum
import os
import secrets
import uuid
from datetime import date, datetime
from decimal import Decimal

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import (
    BigInteger, Boolean, Date, DateTime, Enum, ForeignKey,
    Integer, JSON, Numeric, String, Text, UniqueConstraint, create_engine, func
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def normalize_db_url(raw_url: str) -> str:
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+psycopg://", 1)
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return raw_url


class CredentialCipher:
    def __init__(self, aes_key_b64: str) -> None:
        self._aesgcm = AESGCM(base64.urlsafe_b64decode(aes_key_b64.encode("utf-8")))

    def encrypt(self, plaintext: str) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)

    def decrypt(self, blob: bytes) -> str:
        nonce, ct = blob[:12], blob[12:]
        return self._aesgcm.decrypt(nonce, ct, None).decode("utf-8")


class Base(DeclarativeBase):
    pass


class BotStatus(str, enum.Enum):
    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    WAITING_FOR_MT5_BRIDGE = "WAITING_FOR_MT5_BRIDGE"
    OUTSIDE_SESSION = "OUTSIDE_SESSION"
    RISK_LIMIT_REACHED = "RISK_LIMIT_REACHED"
    CONNECTION_UNHEALTHY = "CONNECTION_UNHEALTHY"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    MANUAL_PAUSE = "MANUAL_PAUSE"


class ExecutionState(str, enum.Enum):
    CREATED = "CREATED"
    RISK_REJECTED = "RISK_REJECTED"
    AI_REJECTED = "AI_REJECTED"
    APPROVED_QUEUED_FOR_MT5 = "APPROVED_QUEUED_FOR_MT5"
    SUBMITTED = "SUBMITTED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_suspended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BrokerAccount(Base):
    __tablename__ = "broker_accounts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    broker: Mapped[str] = mapped_column(String(64), default="Exness", nullable=False)
    mt5_login: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mt5_server: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_password: Mapped[bytes] = mapped_column(nullable=False)
    terminal_dir: Mapped[str] = mapped_column(String(512), nullable=False)
    bridge_token: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    automation_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    bot_status: Mapped[BotStatus] = mapped_column(Enum(BotStatus), default=BotStatus.STOPPED, nullable=False)
    reconciliation_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"), nullable=False)
    equity: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"), nullable=False)
    margin_free: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    connection_status: Mapped[str] = mapped_column(String(64), default="NOT_CONNECTED", nullable=False)
    latest_market_json: Mapped[dict | None] = mapped_column(JSON)
    last_bot_note: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("mt5_login", "mt5_server", name="uq_broker_login_server"),)


class DailyRiskSnapshot(Base):
    __tablename__ = "daily_risk_snapshots"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    broker_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("broker_accounts.id", ondelete="CASCADE"), nullable=False)
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    starting_equity: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    realised_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"), nullable=False)
    unrealised_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"), nullable=False)
    consecutive_losses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    session_trades: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    __table_args__ = (UniqueConstraint("broker_account_id", "trading_date", name="uq_account_day"),)


class ExecutionCommand(Base):
    __tablename__ = "execution_commands"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_order_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    broker_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("broker_accounts.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    stop_loss: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    take_profit: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    state: Mapped[ExecutionState] = mapped_column(Enum(ExecutionState), default=ExecutionState.CREATED, nullable=False)
    broker_ticket: Mapped[int | None] = mapped_column(BigInteger)
    ai_explanation: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def init_db(db_url: str):
    engine = create_engine(normalize_db_url(db_url), pool_pre_ping=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return engine, SessionLocal


def get_or_create_persistent_keys(SessionLocal) -> dict[str, str]:
    """
    Stores session & encryption keys in PostgreSQL so Render/Railway container
    restarts never invalidate user sessions or encrypted MT5 credentials,
    while keeping .env to just 3 variables.
    """
    with SessionLocal() as db:
        row = db.get(SystemSetting, "crypto_keys")
        if row is not None:
            return row.value_json
        keys = {
            "session_secret": secrets.token_urlsafe(64),
            "aes_key_b64": base64.urlsafe_b64encode(os.urandom(32)).decode("utf-8"),
        }
        db.add(SystemSetting(key="crypto_keys", value_json=keys))
        db.commit()
        return keys