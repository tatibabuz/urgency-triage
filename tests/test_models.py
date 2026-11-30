from __future__ import annotations

import pytest
from pydantic import ValidationError

from urgency_triage import (
    ROUTINE_BOOKING_CALENDAR_DAYS,
    SOON_BOOKING_BUSINESS_DAYS,
    FaultMessage,
    Urgency,
    fix_path_for,
)


def test_urgency_is_ordered():
    assert Urgency.ROUTINE < Urgency.SOON < Urgency.SAFETY_URGENT
    assert max([Urgency.SOON, Urgency.SAFETY_URGENT, Urgency.ROUTINE]) is Urgency.SAFETY_URGENT


def test_thresholds_are_unchanged():
    # Changing these needs sign-off; this test makes any change deliberate.
    assert SOON_BOOKING_BUSINESS_DAYS == 3
    assert ROUTINE_BOOKING_CALENDAR_DAYS == 30


def test_safety_urgent_fix_path():
    fp = fix_path_for(Urgency.SAFETY_URGENT, "Fremont Service Center")
    assert fp.service_center == "Fremont Service Center"
    assert fp.booking_deadline_unit == "same_day"
    assert "same day" in fp.customer_contact
    assert "not to drive" in fp.driving_advice
    assert "tow" in fp.booking.lower()
    assert fp.escalate_if == ()


def test_soon_fix_path():
    fp = fix_path_for(Urgency.SOON)
    assert (fp.booking_deadline, fp.booking_deadline_unit) == (3, "business_days")
    assert "drive normally" in fp.driving_advice
    assert {t.escalate_to for t in fp.escalate_if} == {Urgency.SAFETY_URGENT}
    conditions = " ".join(t.condition.lower() for t in fp.escalate_if)
    assert "worsens" in conditions and "warning" in conditions


def test_routine_fix_path():
    fp = fix_path_for(Urgency.ROUTINE)
    assert (fp.booking_deadline, fp.booking_deadline_unit) == (30, "calendar_days")
    assert "work order" in fp.booking
    targets = {t.escalate_to for t in fp.escalate_if}
    assert targets == {Urgency.SOON, Urgency.SAFETY_URGENT}
    braking = [t for t in fp.escalate_if if "braking or steering" in t.condition]
    assert braking and braking[0].escalate_to is Urgency.SAFETY_URGENT


def test_every_urgency_has_a_fix_path():
    for urgency in Urgency:
        assert fix_path_for(urgency).urgency is urgency


def test_fault_message_requires_fields():
    with pytest.raises(ValidationError):
        FaultMessage(message_id="X", channel="email")  # type: ignore[call-arg]


def test_fault_message_ignores_extra_csv_columns():
    msg = FaultMessage(
        message_id="X",
        channel="email",
        vehicle_alert_code="NONE",
        message_subject="s",
        message_text="t.",
        service_center="c",
        customer_name="ignored",  # type: ignore[call-arg]
    )
    assert not hasattr(msg, "customer_name")
