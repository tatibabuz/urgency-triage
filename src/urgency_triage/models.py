"""Pydantic v2 models for fault-message urgency triage."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# --- Thresholds -------------------------------------------------------------
# Do not change these without sign-off from the triage owner (see README).
SOON_BOOKING_BUSINESS_DAYS = 3
ROUTINE_BOOKING_CALENDAR_DAYS = 30


class Urgency(StrEnum):
    """Urgency tag. Ordered: routine < soon < safety_urgent."""

    SAFETY_URGENT = "safety_urgent"
    SOON = "soon"
    ROUTINE = "routine"

    @property
    def rank(self) -> int:
        return _RANK[self]

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Urgency):
            return NotImplemented
        return self.rank < other.rank

    def __le__(self, other: object) -> bool:
        if not isinstance(other, Urgency):
            return NotImplemented
        return self.rank <= other.rank

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, Urgency):
            return NotImplemented
        return self.rank > other.rank

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, Urgency):
            return NotImplemented
        return self.rank >= other.rank


_RANK = {Urgency.ROUTINE: 0, Urgency.SOON: 1, Urgency.SAFETY_URGENT: 2}


class EscalationTrigger(BaseModel):
    """A condition under which a booked case must be re-tagged higher."""

    model_config = ConfigDict(frozen=True)

    condition: str
    escalate_to: Urgency


class FixPath(BaseModel):
    """What the service center does for a given urgency tag."""

    model_config = ConfigDict(frozen=True)

    urgency: Urgency
    service_center: str | None = None
    customer_contact: str
    driving_advice: str
    booking: str
    booking_deadline: int = Field(description="0 means same day.")
    booking_deadline_unit: Literal["same_day", "business_days", "calendar_days"]
    escalate_if: tuple[EscalationTrigger, ...] = Field(
        description="Empty for safety_urgent: there is nothing higher to escalate to."
    )


_FIX_PATHS: dict[Urgency, FixPath] = {
    Urgency.SAFETY_URGENT: FixPath(
        urgency=Urgency.SAFETY_URGENT,
        customer_contact="Contact the customer the same day.",
        driving_advice="Tell the customer not to drive the car until it has been inspected.",
        booking="Arrange a tow, or the earliest available slot, at the car's service center.",
        booking_deadline=0,
        booking_deadline_unit="same_day",
        escalate_if=(),
    ),
    Urgency.SOON: FixPath(
        urgency=Urgency.SOON,
        customer_contact="Contact the customer to book.",
        driving_advice=(
            "Customer may drive normally, but must call back if the symptom worsens "
            "or a warning appears."
        ),
        booking=(
            f"Book at the listed service center within {SOON_BOOKING_BUSINESS_DAYS} business days."
        ),
        booking_deadline=SOON_BOOKING_BUSINESS_DAYS,
        booking_deadline_unit="business_days",
        escalate_if=(
            EscalationTrigger(condition="Symptom worsens.", escalate_to=Urgency.SAFETY_URGENT),
            EscalationTrigger(
                condition="A new warning appears.", escalate_to=Urgency.SAFETY_URGENT
            ),
        ),
    ),
    Urgency.ROUTINE: FixPath(
        urgency=Urgency.ROUTINE,
        customer_contact="No urgent contact; normal work order.",
        driving_advice="Customer drives normally.",
        booking=(
            "Book at the listed service center at the next convenient slot, within "
            f"{ROUTINE_BOOKING_CALENDAR_DAYS} days, as a normal work order."
        ),
        booking_deadline=ROUTINE_BOOKING_CALENDAR_DAYS,
        booking_deadline_unit="calendar_days",
        escalate_if=(
            EscalationTrigger(condition="Symptom worsens.", escalate_to=Urgency.SOON),
            EscalationTrigger(
                condition="Symptom turns out to involve braking or steering.",
                escalate_to=Urgency.SAFETY_URGENT,
            ),
        ),
    ),
}


def fix_path_for(urgency: Urgency, service_center: str | None = None) -> FixPath:
    """Return the fix path for an urgency, bound to a service center if given."""
    return _FIX_PATHS[urgency].model_copy(update={"service_center": service_center})


class FaultMessage(BaseModel):
    """One inbound fault message. Extra CSV columns are ignored."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    message_id: str
    channel: str
    vehicle_alert_code: str = Field(description='Alert code, or "NONE".')
    message_subject: str
    message_text: str
    service_center: str


class RuleMatch(BaseModel):
    """One rule that fired, with the text that made it fire."""

    model_config = ConfigDict(frozen=True)

    rule: str
    urgency: Urgency
    evidence: str


class TriageResult(BaseModel):
    message_id: str
    urgency: Urgency
    fix_path: FixPath
    matched_rules: list[RuleMatch]
    needs_review: bool
    review_reasons: list[str] = Field(default_factory=list)
