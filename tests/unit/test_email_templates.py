"""Unit tests for src/email/templates.py (Phase 7 — Email Channel).

TDD red phase: src/email/templates.py does not exist yet.
All tests must fail with ImportError until the implementation is written.

Behaviour under test:
  - Five public template functions return RenderedEmail dataclass instances
  - RenderedEmail is frozen (immutable after construction)
  - Each template embeds candidate_name and a formatted period_end date
  - body_html contains HTML tags
  - When the DB returns no MessageTemplate row the functions fall back to in-code defaults
  - When the DB returns a MessageTemplate row its subject field overrides the default,
    with {candidate_name} interpolated
"""

from __future__ import annotations

import uuid
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

_CANDIDATE = "Alice Smith"
_CLIENT = "Acme Corp"
_PERIOD = date(2025, 3, 7)
_TENANT_ID = uuid.uuid4()


# ---------------------------------------------------------------------------
# Session mock helper — simulates no DB row present
# ---------------------------------------------------------------------------


def _mock_session_no_db_row() -> AsyncMock:
    sess = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    sess.execute.return_value = result
    return sess


# ---------------------------------------------------------------------------
# Lazy imports — deferred so collection doesn't fail with ImportError
# (pytest collects all parametrize markers at import time, so we must import
# the functions themselves inside each test body)
# ---------------------------------------------------------------------------


def _import_templates():
    from src.email.templates import (  # noqa: PLC0415
        agent_ended_placement_recruiter,
        biz_outreach_request_recruiter,
        consecutive_miss_employee,
        consecutive_miss_recruiter,
        contact_candidate_to_end_placement,
    )
    return (
        consecutive_miss_recruiter,
        consecutive_miss_employee,
        agent_ended_placement_recruiter,
        contact_candidate_to_end_placement,
        biz_outreach_request_recruiter,
    )


def _import_rendered_email():
    from src.email.templates import RenderedEmail  # noqa: PLC0415
    return RenderedEmail


# ---------------------------------------------------------------------------
# RenderedEmail dataclass contract
# ---------------------------------------------------------------------------


async def test_rendered_email_is_frozen() -> None:
    """Assigning to a field of RenderedEmail must raise (frozen dataclass)."""
    RenderedEmail = _import_rendered_email()
    obj = RenderedEmail(subject="s", body_html="<p>h</p>", body_text="t")
    with pytest.raises((AttributeError, TypeError)):
        obj.subject = "mutated"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# consecutive_miss_recruiter
# ---------------------------------------------------------------------------


async def test_consecutive_miss_recruiter_returns_rendered_email() -> None:
    """Function must return a RenderedEmail instance."""
    RenderedEmail = _import_rendered_email()
    fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert isinstance(result, RenderedEmail)


async def test_consecutive_miss_recruiter_subject_non_empty() -> None:
    fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert result.subject


async def test_consecutive_miss_recruiter_body_text_contains_candidate_name() -> None:
    fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_text


async def test_consecutive_miss_recruiter_body_text_contains_formatted_period() -> None:
    fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "03/07/2025" in result.body_text


async def test_consecutive_miss_recruiter_body_html_contains_candidate_name() -> None:
    fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_html


async def test_consecutive_miss_recruiter_body_html_has_tags() -> None:
    fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "<" in result.body_html and ">" in result.body_html


# ---------------------------------------------------------------------------
# consecutive_miss_employee
# ---------------------------------------------------------------------------


async def test_consecutive_miss_employee_returns_rendered_email() -> None:
    RenderedEmail = _import_rendered_email()
    _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert isinstance(result, RenderedEmail)


async def test_consecutive_miss_employee_subject_non_empty() -> None:
    _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert result.subject


async def test_consecutive_miss_employee_body_text_contains_candidate_name() -> None:
    _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_text


async def test_consecutive_miss_employee_body_text_contains_formatted_period() -> None:
    _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "03/07/2025" in result.body_text


async def test_consecutive_miss_employee_body_html_contains_candidate_name() -> None:
    _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_html


async def test_consecutive_miss_employee_body_html_has_tags() -> None:
    _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "<" in result.body_html and ">" in result.body_html


# ---------------------------------------------------------------------------
# agent_ended_placement_recruiter
# ---------------------------------------------------------------------------


async def test_agent_ended_placement_recruiter_returns_rendered_email() -> None:
    RenderedEmail = _import_rendered_email()
    _, _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert isinstance(result, RenderedEmail)


async def test_agent_ended_placement_recruiter_subject_non_empty() -> None:
    _, _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert result.subject


async def test_agent_ended_placement_recruiter_body_text_contains_candidate_name() -> None:
    _, _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_text


async def test_agent_ended_placement_recruiter_body_text_contains_formatted_period() -> None:
    _, _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "03/07/2025" in result.body_text


async def test_agent_ended_placement_recruiter_body_html_contains_candidate_name() -> None:
    _, _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_html


async def test_agent_ended_placement_recruiter_body_html_has_tags() -> None:
    _, _, fn, *_ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "<" in result.body_html and ">" in result.body_html


# ---------------------------------------------------------------------------
# contact_candidate_to_end_placement
# ---------------------------------------------------------------------------


async def test_contact_candidate_to_end_placement_returns_rendered_email() -> None:
    RenderedEmail = _import_rendered_email()
    _, _, _, fn, _ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert isinstance(result, RenderedEmail)


async def test_contact_candidate_to_end_placement_subject_non_empty() -> None:
    _, _, _, fn, _ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert result.subject


async def test_contact_candidate_to_end_placement_body_text_contains_candidate_name() -> None:
    _, _, _, fn, _ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_text


async def test_contact_candidate_to_end_placement_body_text_contains_formatted_period() -> None:
    _, _, _, fn, _ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "03/07/2025" in result.body_text


async def test_contact_candidate_to_end_placement_body_html_contains_candidate_name() -> None:
    _, _, _, fn, _ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_html


async def test_contact_candidate_to_end_placement_body_html_has_tags() -> None:
    _, _, _, fn, _ = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "<" in result.body_html and ">" in result.body_html


# ---------------------------------------------------------------------------
# biz_outreach_request_recruiter
# ---------------------------------------------------------------------------


async def test_biz_outreach_request_recruiter_returns_rendered_email() -> None:
    RenderedEmail = _import_rendered_email()
    *_, fn = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert isinstance(result, RenderedEmail)


async def test_biz_outreach_request_recruiter_subject_non_empty() -> None:
    *_, fn = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert result.subject


async def test_biz_outreach_request_recruiter_body_text_contains_candidate_name() -> None:
    *_, fn = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_text


async def test_biz_outreach_request_recruiter_body_text_contains_formatted_period() -> None:
    *_, fn = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "03/07/2025" in result.body_text


async def test_biz_outreach_request_recruiter_body_html_contains_candidate_name() -> None:
    *_, fn = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert _CANDIDATE in result.body_html


async def test_biz_outreach_request_recruiter_body_html_has_tags() -> None:
    *_, fn = _import_templates()
    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert "<" in result.body_html and ">" in result.body_html


# ---------------------------------------------------------------------------
# DB override: MessageTemplate row subject takes precedence
# ---------------------------------------------------------------------------


async def test_db_override_subject_takes_precedence() -> None:
    """When the DB returns a MessageTemplate with a subject template, it overrides the default."""
    from src.db.models import MessageTemplate  # noqa: PLC0415
    fn, *_ = _import_templates()

    mock_template = MagicMock(spec=MessageTemplate)
    mock_template.subject = "Custom: {candidate_name}"
    mock_template.body_html = None
    mock_template.body_text = None

    sess = AsyncMock()
    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = mock_template
    sess.execute.return_value = result_mock

    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)
    assert result.subject == "Custom: Alice Smith"


# ---------------------------------------------------------------------------
# Parametrize: all 5 functions return RenderedEmail with non-trivial lengths
# ---------------------------------------------------------------------------


_TEMPLATE_FN_NAMES = [
    "consecutive_miss_recruiter",
    "consecutive_miss_employee",
    "agent_ended_placement_recruiter",
    "contact_candidate_to_end_placement",
    "biz_outreach_request_recruiter",
]


@pytest.mark.parametrize("fn_name", _TEMPLATE_FN_NAMES)
async def test_all_template_functions_return_non_trivial_rendered_email(fn_name: str) -> None:
    """Every template function returns a RenderedEmail whose fields exceed minimum lengths."""
    import importlib  # noqa: PLC0415
    mod = importlib.import_module("src.email.templates")
    fn = getattr(mod, fn_name)
    RenderedEmail = _import_rendered_email()

    sess = _mock_session_no_db_row()
    result = await fn(sess, _TENANT_ID, candidate_name=_CANDIDATE, client_name=_CLIENT, period_end=_PERIOD)

    assert isinstance(result, RenderedEmail)
    assert len(result.subject) > 5
    assert len(result.body_html) > 10
    assert len(result.body_text) > 10
