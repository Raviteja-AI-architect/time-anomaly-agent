"""SQLAlchemy 2.x ORM models — one class per table, migration-order."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    SmallInteger,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db.base import Base


# ---------------------------------------------------------------------------
# Migration 001 — tenants (platform-wide, no RLS)
# ---------------------------------------------------------------------------


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    twilio_messaging_service_sid: Mapped[str | None] = mapped_column(Text, nullable=True)
    bullhorn_rest_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Migration 002 — placements + timesheets (RLS)
# ---------------------------------------------------------------------------


class Placement(Base):
    __tablename__ = "placements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "bullhorn_id", name="uq_placements_tenant_bh_id"),
        Index("idx_placements_tenant_bh_id", "tenant_id", "bullhorn_id"),
        Index("idx_placements_tenant_employment", "tenant_id", "employment_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    bullhorn_id: Mapped[str] = mapped_column(Text, nullable=False)
    candidate_name: Mapped[str] = mapped_column(Text, nullable=False)
    job_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    pay_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    bill_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    ot_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str | None] = mapped_column(Text, nullable=True)
    timesheet_cycle_frequency: Mapped[str | None] = mapped_column(Text, nullable=True)
    timesheet_cycle_anchor_day: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    employment_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


class Timesheet(Base):
    __tablename__ = "timesheets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "bullhorn_id", name="uq_timesheets_tenant_bh_id"),
        Index("idx_timesheets_tenant_placement_week", "tenant_id", "placement_id", "week_ending"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    bullhorn_id: Mapped[str] = mapped_column(Text, nullable=False)
    placement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("placements.id", ondelete="CASCADE"), nullable=False
    )
    week_ending: Mapped[date] = mapped_column(Date, nullable=False)
    regular_hours: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    ot_hours: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    total_hours: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    bill_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    ot_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[str] = mapped_column(Text, server_default="Submitted", nullable=False)
    raw_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Migration 003 — agent_alerts + agent_alert_events (RLS, append-only events)
# ---------------------------------------------------------------------------


class AgentAlert(Base):
    __tablename__ = "agent_alerts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "placement_id", "pay_period_end", "alert_type",
            name="uq_agent_alerts_idempotency",
        ),
        Index("idx_agent_alerts_tenant_state", "tenant_id", "state"),
        Index(
            "idx_agent_alerts_tenant_placement_period",
            "tenant_id", "placement_id", "pay_period_start",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    placement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("placements.id", ondelete="CASCADE"), nullable=False
    )
    alert_type: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, server_default="medium", nullable=False)
    state: Mapped[str] = mapped_column(Text, server_default="detected", nullable=False)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    pay_period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    pay_period_end: Mapped[date] = mapped_column(Date, nullable=False)
    trigger_context: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    langgraph_thread_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    outreach_sent_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    first_reminder_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    escalated_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


class AgentAlertEvent(Base):
    """Append-only audit event stream. DB trigger blocks UPDATE/DELETE."""

    __tablename__ = "agent_alert_events"
    __table_args__ = (
        Index("idx_agent_alert_events_alert_created", "alert_id", "created_at"),
        Index("idx_agent_alert_events_tenant_alert", "tenant_id", "alert_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    alert_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_alerts.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_type: Mapped[str] = mapped_column(Text, server_default="agent", nullable=False)
    actor_id: Mapped[str] = mapped_column(Text, server_default="time_anomaly", nullable=False)
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    reversal_available: Mapped[bool] = mapped_column(
        Boolean, server_default="false", nullable=False
    )
    prior_state_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reverses_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_alert_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    # No updated_at — append-only enforced at DB level


# ---------------------------------------------------------------------------
# Migration 004 — exception_registry + agent_settings (RLS)
# ---------------------------------------------------------------------------


class ExceptionRegistry(Base):
    __tablename__ = "exception_registry"
    __table_args__ = (
        Index(
            "idx_exception_registry_lookup",
            "tenant_id", "agent_id", "alert_type", "entity_type", "entity_id",
        ),
        CheckConstraint(
            "(scope = 'PERMANENT' AND period_end_date IS NULL)"
            " OR (scope = 'CYCLE' AND period_end_date IS NOT NULL)",
            name="chk_exception_registry_scope_periodicity",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(Text, server_default="time_anomaly", nullable=False)
    alert_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, server_default="placement", nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger_context: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True)
    period_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    magnitude_threshold: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    original_magnitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


class AgentSetting(Base):
    __tablename__ = "agent_settings"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "agent_type", "setting_key",
            name="uq_agent_settings_tenant_type_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    agent_type: Mapped[str] = mapped_column(Text, server_default="time_anomaly", nullable=False)
    setting_key: Mapped[str] = mapped_column(Text, nullable=False)
    setting_value: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Migration 005 — bullhorn_credentials (RLS, one per tenant)
# ---------------------------------------------------------------------------


class BullhornCredentials(Base):
    __tablename__ = "bullhorn_credentials"
    __table_args__ = (
        Index("idx_bullhorn_credentials_tenant", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    encrypted_access_token: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    token_expires_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False
    )
    rest_url: Mapped[str] = mapped_column(Text, nullable=False)
    auth_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Migration 008 — sms_conversations (RLS)
# ---------------------------------------------------------------------------


class SmsConversation(Base):
    __tablename__ = "sms_conversations"
    __table_args__ = (
        UniqueConstraint("alert_id", name="uq_sms_conversations_alert"),
        Index(
            "idx_sms_conversations_tenant_phone_state",
            "tenant_id", "phone_number", "conversation_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    alert_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_alerts.id", ondelete="CASCADE"), nullable=False
    )
    phone_number: Mapped[str] = mapped_column(Text, nullable=False)
    conversation_state: Mapped[str] = mapped_column(Text, nullable=False)
    turns: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=func.cast("[]", JSONB), nullable=False
    )
    last_inbound_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    last_outbound_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Migration 009 — dashboard_users (RLS, one per tenant+email pair)
# ---------------------------------------------------------------------------


class DashboardUser(Base):
    __tablename__ = "dashboard_users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_dashboard_users_tenant_email"),
        Index("idx_dashboard_users_tenant_email", "tenant_id", "email"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(Text, nullable=False)
    hashed_password: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, server_default="viewer", nullable=False)
    full_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Migration 010 — message_templates + email_sends (RLS)
# ---------------------------------------------------------------------------


class MessageTemplate(Base):
    """Per-tenant or platform-default (tenant_id IS NULL) email templates.

    Platform defaults are inserted by migrations running as superuser, which
    bypasses the RLS WITH CHECK policy. The app role has SELECT only.
    """

    __tablename__ = "message_templates"
    __table_args__ = (
        # Partial unique indexes because a standard UNIQUE constraint treats
        # NULL as distinct from NULL, allowing duplicate platform-default rows.
        Index(
            "uq_msg_tmpl_tenant",
            "tenant_id",
            "template_key",
            "language",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL"),
        ),
        Index(
            "uq_msg_tmpl_platform",
            "template_key",
            "language",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=True,
    )
    template_key: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, server_default="en", nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


class EmailSend(Base):
    """Idempotency log for emails dispatched via Resend.

    One row per (alert_id, template_key). No updates ever happen — the table
    has no updated_at column and the app role holds SELECT + INSERT only.
    """

    __tablename__ = "email_sends"
    __table_args__ = (
        UniqueConstraint("alert_id", "template_key", name="uq_email_sends_alert_template"),
        Index("idx_email_sends_tenant_alert", "tenant_id", "alert_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    alert_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_alerts.id", ondelete="CASCADE"), nullable=False
    )
    template_key: Mapped[str] = mapped_column(Text, nullable=False)
    resend_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_email: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), nullable=False
    )


__all__ = [
    "Base",
    "Tenant",
    "Placement",
    "Timesheet",
    "AgentAlert",
    "AgentAlertEvent",
    "ExceptionRegistry",
    "AgentSetting",
    "BullhornCredentials",
    "SmsConversation",
    "DashboardUser",
    "MessageTemplate",
    "EmailSend",
]
