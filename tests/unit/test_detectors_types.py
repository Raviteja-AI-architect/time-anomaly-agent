"""Unit tests for src/agent/detectors/types.py — pure dataclass structure.

No DB. No network. Asserts shape, defaults, and JSON-serializability of
trigger_context. Detector behavior is tested elsewhere; here we just pin
down the contract that every detector returns.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import is_dataclass
from datetime import date
from decimal import Decimal


def test_time_anomaly_config_defaults_match_brd() -> None:
    from src.agent.detectors.types import TimeAnomalyConfig

    cfg = TimeAnomalyConfig()
    assert cfg.consecutive_missing_threshold == 2
    assert cfg.reg_hours_limit == Decimal("40.0")
    assert cfg.ot_hours_limit == Decimal("16.0")
    assert cfg.total_hours_limit == Decimal("60.0")
    assert cfg.variance_tolerance == Decimal("0.20")
    assert cfg.variance_lookback_periods == 8
    assert cfg.variance_comparison_basis == "employee"
    assert cfg.disabled_detectors == frozenset()
    assert cfg.sla_minutes == 1440


def test_time_anomaly_config_overrides() -> None:
    from src.agent.detectors.types import TimeAnomalyConfig

    cfg = TimeAnomalyConfig(
        consecutive_missing_threshold=3,
        disabled_detectors=frozenset({"a2", "c_variance"}),
    )
    assert cfg.consecutive_missing_threshold == 3
    assert "a2" in cfg.disabled_detectors
    assert "c_variance" in cfg.disabled_detectors


def test_detect_context_required_fields() -> None:
    from src.agent.detectors.types import DetectContext, TimeAnomalyConfig

    ctx = DetectContext(
        tenant_id=uuid.uuid4(),
        as_of_date=date(2025, 4, 27),
        config=TimeAnomalyConfig(),
        session=object(),  # session is duck-typed; integration tests use real AsyncSession
    )
    assert is_dataclass(ctx)
    assert ctx.tenant_id is not None
    assert ctx.as_of_date == date(2025, 4, 27)
    assert isinstance(ctx.config, TimeAnomalyConfig)


def test_alert_candidate_required_fields() -> None:
    from src.agent.detectors.types import AlertCandidate

    candidate = AlertCandidate(
        tenant_id=uuid.uuid4(),
        placement_id=uuid.uuid4(),
        alert_type="A1",
        severity="MEDIUM",
        period_end_date=date(2025, 4, 27),
        period_start_date=date(2025, 4, 21),
        trigger_context={"reason": "no timesheet for period"},
    )
    assert is_dataclass(candidate)
    assert candidate.alert_type == "A1"
    assert candidate.severity == "MEDIUM"
    assert candidate.period_start_date == date(2025, 4, 21)


def test_alert_candidate_period_start_optional() -> None:
    """period_start_date may be None for detectors that don't compute the start (e.g. C)."""
    from src.agent.detectors.types import AlertCandidate

    candidate = AlertCandidate(
        tenant_id=uuid.uuid4(),
        placement_id=uuid.uuid4(),
        alert_type="C_TOTAL",
        severity="HIGH",
        period_end_date=date(2025, 4, 27),
        period_start_date=None,
        trigger_context={"hours_total": "65.0", "limit": "60.0"},
    )
    assert candidate.period_start_date is None


def test_alert_candidate_trigger_context_must_be_json_serializable() -> None:
    """trigger_context lands in a JSON column — must round-trip through json.dumps."""
    from src.agent.detectors.types import AlertCandidate

    candidate = AlertCandidate(
        tenant_id=uuid.uuid4(),
        placement_id=uuid.uuid4(),
        alert_type="C_VARIANCE",
        severity="MEDIUM",
        period_end_date=date(2025, 4, 27),
        period_start_date=None,
        trigger_context={
            "actual": "42.0",
            "expected": "40.0",
            "variance_pct": "0.05",
            "basis": "employee",
        },
    )
    encoded = json.dumps(candidate.trigger_context)
    decoded = json.loads(encoded)
    assert decoded["basis"] == "employee"
