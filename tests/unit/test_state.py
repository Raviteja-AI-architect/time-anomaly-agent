"""Unit tests for TimeAnomalyAlertState — verifies the TypedDict contract
that every node in the graph depends on."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from src.agent.state import TimeAnomalyAlertState


def _base() -> TimeAnomalyAlertState:
    return TimeAnomalyAlertState(
        alert_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        placement_id=uuid.uuid4(),
        period_end_date=date(2026, 5, 2),
        alert_type="A1",
        severity="MEDIUM",
        alert_state="NEW",
        error_message=None,
        retry_count=0,
        confirm_intent_confirmed=False,
        detected_alert_ids=[],
    )


def test_state_instantiates_with_required_fields():
    s = _base()
    assert s["alert_type"] == "A1"
    assert s["severity"] == "MEDIUM"
    assert s["alert_state"] == "NEW"


def test_state_optional_sms_fields_default_none():
    s = _base()
    assert s.get("sms_conversation_id") is None
    assert s.get("outbound_sms_body") is None
    assert s.get("inbound_sms_body") is None
    assert s.get("employee_reply_choice") is None


def test_state_optional_hitl_fields_default_none():
    s = _base()
    assert s.get("hitl_request_id") is None
    assert s.get("hitl_recommended_action") is None
    assert s.get("hitl_deeplink_url") is None


def test_state_optional_bullhorn_fields_default_none():
    s = _base()
    assert s.get("new_placement_end_date") is None
    assert s.get("new_placement_status") is None
    assert s.get("charge_hold_id") is None
    assert s.get("placement_note_text") is None
    assert s.get("bullhorn_write_result") is None


def test_state_optional_recruiter_email_fields_default_none():
    s = _base()
    assert s.get("recruiter_email_address") is None
    assert s.get("recruiter_email_subject") is None
    assert s.get("recruiter_email_body") is None


def test_state_detected_alert_ids_is_list():
    s = _base()
    assert isinstance(s["detected_alert_ids"], list)


def test_state_retry_count_is_int():
    s = _base()
    assert isinstance(s["retry_count"], int)


def test_state_confirm_intent_starts_false():
    s = _base()
    assert s["confirm_intent_confirmed"] is False


def test_state_error_message_can_be_set():
    s = _base()
    s["error_message"] = "something broke"
    assert s["error_message"] == "something broke"


def test_state_is_dict_subclass():
    s = _base()
    assert isinstance(s, dict)


def test_state_all_expected_keys_exist():
    expected = {
        "alert_id", "tenant_id", "placement_id", "period_end_date",
        "alert_type", "severity", "alert_state", "error_message", "retry_count",
        "confirm_intent_confirmed", "detected_alert_ids",
    }
    s = _base()
    assert expected.issubset(s.keys())
