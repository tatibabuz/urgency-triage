"""Deterministic urgency triage for vehicle fault messages."""

from .models import (
    ROUTINE_BOOKING_CALENDAR_DAYS,
    SOON_BOOKING_BUSINESS_DAYS,
    EscalationTrigger,
    FaultMessage,
    FixPath,
    RuleMatch,
    TriageResult,
    Urgency,
    fix_path_for,
)
from .rules import RULES, Rule, triage, triage_many

__all__ = [
    "ROUTINE_BOOKING_CALENDAR_DAYS",
    "RULES",
    "SOON_BOOKING_BUSINESS_DAYS",
    "EscalationTrigger",
    "FaultMessage",
    "FixPath",
    "Rule",
    "RuleMatch",
    "TriageResult",
    "Urgency",
    "fix_path_for",
    "triage",
    "triage_many",
]
