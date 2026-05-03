"""Unit tests for SMS outbound body templates.

All templates are pure functions — no DB, no Twilio.
"""

from __future__ import annotations

from datetime import date

import pytest

from src.sms.templates import (
    bte_link_sms,
    consecutive_miss_sms,
    first_miss_initial_sms,
    gather_end_date_sms,
    gather_end_reason_sms,
    hours_over_limit_sms,
)

_PERIOD = date(2025, 3, 7)
_NAME = "Alice Smith"


class TestFirstMissInitialSms:
    def test_contains_candidate_name(self):
        body = first_miss_initial_sms(_PERIOD, _NAME)
        assert _NAME in body

    def test_contains_formatted_date(self):
        body = first_miss_initial_sms(_PERIOD, _NAME)
        assert "03/07/2025" in body

    def test_contains_four_numbered_choices(self):
        body = first_miss_initial_sms(_PERIOD, _NAME)
        for n in ("1", "2", "3", "4"):
            assert n in body

    def test_non_empty(self):
        assert first_miss_initial_sms(_PERIOD, _NAME)


class TestConsecutiveMissSms:
    def test_contains_candidate_name(self):
        body = consecutive_miss_sms(_PERIOD, _NAME)
        assert _NAME in body

    def test_contains_formatted_date(self):
        body = consecutive_miss_sms(_PERIOD, _NAME)
        assert "03/07/2025" in body

    def test_contains_four_numbered_choices(self):
        body = consecutive_miss_sms(_PERIOD, _NAME)
        for n in ("1", "2", "3", "4"):
            assert n in body

    def test_non_empty(self):
        assert consecutive_miss_sms(_PERIOD, _NAME)


class TestBteLinkSms:
    def test_contains_url(self):
        url = "https://bte.example.com/deeplink/abc123"
        body = bte_link_sms(url)
        assert url in body

    def test_non_empty(self):
        assert bte_link_sms("https://example.com")


class TestHoursOverLimitSms:
    def test_contains_candidate_name(self):
        body = hours_over_limit_sms(_PERIOD, _NAME)
        assert _NAME in body

    def test_contains_formatted_date(self):
        body = hours_over_limit_sms(_PERIOD, _NAME)
        assert "03/07/2025" in body

    def test_contains_four_numbered_choices(self):
        body = hours_over_limit_sms(_PERIOD, _NAME)
        for n in ("1", "2", "3", "4"):
            assert n in body

    def test_non_empty(self):
        assert hours_over_limit_sms(_PERIOD, _NAME)


class TestGatherEndDateSms:
    def test_mentions_date_format(self):
        body = gather_end_date_sms()
        assert "MM/DD/YYYY" in body or "date" in body.lower()

    def test_non_empty(self):
        assert gather_end_date_sms()


class TestGatherEndReasonSms:
    def test_contains_four_choices(self):
        body = gather_end_reason_sms()
        for n in ("1", "2", "3", "4"):
            assert n in body

    def test_non_empty(self):
        assert gather_end_reason_sms()


@pytest.mark.parametrize(
    "fn,args",
    [
        (first_miss_initial_sms, (_PERIOD, _NAME)),
        (consecutive_miss_sms, (_PERIOD, _NAME)),
        (bte_link_sms, ("https://example.com",)),
        (hours_over_limit_sms, (_PERIOD, _NAME)),
        (gather_end_date_sms, ()),
        (gather_end_reason_sms, ()),
    ],
)
def test_all_templates_return_str(fn, args):
    result = fn(*args)
    assert isinstance(result, str)
    assert len(result) > 10
