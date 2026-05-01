from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class TimeAnomalyConfig:
    """Per-tenant detector configuration. Defaults match BRD §Configuration Keys.

    All numeric thresholds are exclusive — a value exactly at the limit does NOT trigger.
    """

    consecutive_missing_threshold: int = 2
    reg_hours_limit: Decimal = Decimal("40.0")
    ot_hours_limit: Decimal = Decimal("16.0")
    total_hours_limit: Decimal = Decimal("60.0")
    variance_tolerance: Decimal = Decimal("0.20")
    variance_lookback_periods: int = 8
    variance_comparison_basis: str = "employee"
    disabled_detectors: frozenset[str] = field(default_factory=frozenset)
    sla_minutes: int = 1440


@dataclass
class DetectContext:
    """Inputs passed to every detector. `session` is tenant-scoped (RLS already set)
    via get_tenant_session(tenant_id) at the call site."""

    tenant_id: UUID
    as_of_date: date
    config: TimeAnomalyConfig
    session: Any  # AsyncSession — typed Any to keep this module DB-agnostic for unit tests


@dataclass
class AlertCandidate:
    """Detector output — caller persists with the (tenant, placement, period_end, type)
    UNIQUE constraint serving as the idempotency key."""

    tenant_id: UUID
    placement_id: UUID
    alert_type: str  # 'A1' | 'A2' | 'B' | 'C_REG' | 'C_OT' | 'C_TOTAL' | 'C_VARIANCE'
    severity: str  # 'MEDIUM' | 'HIGH'
    period_end_date: date
    period_start_date: date | None
    trigger_context: dict[str, Any]
