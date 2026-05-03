"""Outbound SMS body templates.

All functions accept template parameters and return formatted strings.
No customer-specific text is hard-coded.
"""

from __future__ import annotations

from datetime import date


def first_miss_initial_sms(period_end_date: date, candidate_name: str) -> str:
    """Initial outreach for a first missed timesheet submission."""
    return (
        f"Hi {candidate_name}, your timesheet for the week ending "
        f"{period_end_date.strftime('%m/%d/%Y')} has not been submitted.\n\n"
        "Please reply with a number:\n"
        "1 - I will submit it shortly\n"
        "2 - I already submitted it\n"
        "3 - I am no longer on this assignment\n"
        "4 - I need help"
    )


def consecutive_miss_sms(period_end_date: date, candidate_name: str) -> str:
    """Outreach for multiple consecutive missed timesheet periods."""
    return (
        f"Hi {candidate_name}, you have multiple timesheets overdue. "
        f"The most recent period ended {period_end_date.strftime('%m/%d/%Y')}.\n\n"
        "Please reply with a number:\n"
        "1 - I will submit them shortly\n"
        "2 - I already submitted them\n"
        "3 - I am no longer on this assignment\n"
        "4 - I need help"
    )


def bte_link_sms(bte_url: str) -> str:
    """Provide a BTE deep-link for the recipient to action."""
    return f"Please review and take action here: {bte_url}"


def hours_over_limit_sms(period_end_date: date, candidate_name: str) -> str:
    """Outreach when submitted hours exceed expected thresholds."""
    return (
        f"Hi {candidate_name}, your timesheet for the week ending "
        f"{period_end_date.strftime('%m/%d/%Y')} shows hours outside the expected range.\n\n"
        "Please reply with a number:\n"
        "1 - The hours are correct\n"
        "2 - I made an error and will resubmit\n"
        "3 - I am no longer on this assignment\n"
        "4 - I need help"
    )


def gather_end_date_sms() -> str:
    """Ask the employee for their last day on the assignment."""
    return (
        "Please reply with your last day on this assignment "
        "(MM/DD/YYYY or YYYY-MM-DD)."
    )


def gather_end_reason_sms() -> str:
    """Ask the employee why the assignment ended."""
    return (
        "Thank you. Why did this assignment end?\n\n"
        "1 - Assignment completed as planned\n"
        "2 - Terminated by client or agency\n"
        "3 - Candidate left voluntarily\n"
        "4 - Other / unsure"
    )
