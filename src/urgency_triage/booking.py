"""Book every tagged fault message into one open service slot this week.

    python -m urgency_triage.booking TAGGED.csv SLOTS.csv SCHEDULE.csv [--llm]

The booking TOOL enforces the rules; the model (with --llm) only chooses
among slots the tool allows, by calling `book_slot` once per message.

Rules
- One message per slot, one slot per message.
- Order: safety_urgent, then soon, then routine; oldest received_at first.
- safety_urgent: same day (the first slot day) in a service_center_bay. If
  none is left: a same-day mobile_service_visit, else the earliest later
  bay. Both are overflow: same-day call, "do not drive", needs_review.
- soon: within 3 business days (day 1 = the first slot day), mobile visit
  or bay.
- routine: by the last slot day. Digital faults (app, screen, key, range,
  software) prefer remote_ota_or_diagnostic or support_callback; physical
  faults prefer mobile_service_visit or a bay. Saturday is used last.
- A routine or soon booking may not take a same-day bay while any
  safety_urgent message is still unbooked.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Literal, TextIO

from pydantic import BaseModel, ValidationError

from .llm import LLMConfigError, LLMFatalError, OpenRouterClient, load_dotenv
from .models import SOON_BOOKING_BUSINESS_DAYS, Urgency

SlotType = Literal[
    "service_center_bay", "mobile_service_visit", "remote_ota_or_diagnostic", "support_callback"
]
BAY: SlotType = "service_center_bay"
MOBILE: SlotType = "mobile_service_visit"
REMOTE: SlotType = "remote_ota_or_diagnostic"
CALLBACK: SlotType = "support_callback"

DIGITAL_TYPES: tuple[SlotType, ...] = (REMOTE, CALLBACK, MOBILE, BAY)
PHYSICAL_TYPES: tuple[SlotType, ...] = (MOBILE, BAY)
SOON_TYPES: tuple[SlotType, ...] = (MOBILE, BAY)

OVERFLOW_SAME_DAY_MOBILE = "same_day_mobile"
OVERFLOW_LATER_BAY = "later_bay"
OVERFLOW_NOTE = "Same-day call: do not drive until inspected; tow if needed."

MAX_CANDIDATES = 12
SCHEDULE_COLUMNS = [
    "message_id",
    "urgency",
    "slot_id",
    "slot_date",
    "slot_start_time",
    "slot_type",
    "overflow",
    "unbooked_reason",
    "booked_by",
    "needs_review",
    "note",
]

_PHYSICAL = re.compile(
    r"\b(charge\s+port|charg\w*\s+(?:door|flap|cover)|flap|latch\w*|wipers?|washer|blades?"
    r"|rattl\w*|clunk\w*|knock\w*|thump\w*|bouncy|suspension|heat\w*|fan|blower|defrost"
    r"|tyres?|tires?|smell\w*|hum|door\s+handle|vents?|seat\s+heater)\b",
    re.IGNORECASE,
)
_DIGITAL = re.compile(
    r"\b(app|log\s*in|login|password|sign[-\s]?in|screen|touchscreen|reboot\w*|phone\s+key"
    r"|key\s+card|fob|pair\w*|software|update|offline|range|battery|charging|supercharg\w*"
    r"|odometer|mileage|account|profile|camera|brightness|memory|chime)\b",
    re.IGNORECASE,
)


# --- Data ---------------------------------------------------------------------
class Slot(BaseModel):
    slot_id: str
    slot_date: date
    slot_start_time: str
    duration_minutes: int
    slot_type: SlotType
    bay_id: str
    technician_id: str
    status: str

    @property
    def is_saturday(self) -> bool:
        return self.slot_date.weekday() == 5

    def sort_key(self) -> tuple:
        return (self.is_saturday, self.slot_date, self.slot_start_time, self.slot_id)

    def brief(self) -> dict:
        return {
            "slot_id": self.slot_id,
            "date": self.slot_date.isoformat(),
            "day": self.slot_date.strftime("%a"),
            "start": self.slot_start_time,
            "minutes": self.duration_minutes,
            "type": self.slot_type,
        }


@dataclass(frozen=True)
class TaggedMessage:
    message_id: str
    urgency: Urgency
    received_at: str
    alert_code: str
    evidence: tuple[str, ...]
    needs_review: bool

    @property
    def kind(self) -> Literal["safety", "soon", "digital", "physical"]:
        if self.urgency is Urgency.SAFETY_URGENT:
            return "safety"
        if self.urgency is Urgency.SOON:
            return "soon"
        text = " ".join(self.evidence)
        if _PHYSICAL.search(text):
            return "physical"
        if _DIGITAL.search(text) or self.alert_code == "UI_a004":
            return "digital"
        return "physical"

    def brief(self) -> dict:
        """What the model sees: no names, no VINs, no raw message text."""
        return {
            "message_id": self.message_id,
            "urgency": self.urgency.value,
            "alert_code": self.alert_code,
            "fault_kind": self.kind,
            "evidence": list(self.evidence),
        }


def load_slots(path: Path) -> list[Slot]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        slots = [Slot.model_validate(r) for r in csv.DictReader(fh)]
    return [s for s in slots if s.status == "open"]


def load_tagged(path: Path) -> list[TaggedMessage]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        matched = json.loads(r.get("matched_rules") or "[]")
        out.append(
            TaggedMessage(
                message_id=r["message_id"],
                urgency=Urgency(r["urgency"]),
                received_at=r.get("received_at", ""),
                alert_code=r.get("vehicle_alert_code", ""),
                evidence=tuple(dict.fromkeys(m["evidence"] for m in matched)),
                needs_review=r.get("needs_review", "").upper() == "TRUE",
            )
        )
    return out


def booking_order(messages: list[TaggedMessage]) -> list[TaggedMessage]:
    return sorted(messages, key=lambda m: (-m.urgency.rank, m.received_at, m.message_id))


def add_business_days(start: date, days: int) -> date:
    d, left = start, days
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d


# --- The booking tool ---------------------------------------------------------
@dataclass
class Booking:
    message: TaggedMessage
    slot: Slot | None
    overflow: str = ""
    unbooked_reason: str = ""
    booked_by: str = ""
    needs_review: bool = False
    note: str = ""


@dataclass
class BookResult:
    ok: bool
    reason: str = ""
    booking: Booking | None = None


@dataclass
class BookingBook:
    """Holds the slots and enforces every booking rule."""

    slots: list[Slot]
    pending_safety: set[str] = field(default_factory=set)
    taken: dict[str, str] = field(default_factory=dict)  # slot_id -> message_id
    bookings: dict[str, Booking] = field(default_factory=dict)  # message_id -> Booking

    def __post_init__(self) -> None:
        self.by_id = {s.slot_id: s for s in self.slots}
        if len(self.by_id) != len(self.slots):
            raise ValueError("duplicate slot_id in slots file")
        self.same_day = min(s.slot_date for s in self.slots)
        self.last_day = max(s.slot_date for s in self.slots)
        self.soon_deadline = add_business_days(self.same_day, SOON_BOOKING_BUSINESS_DAYS - 1)

    def register(self, messages: list[TaggedMessage]) -> None:
        self.pending_safety = {m.message_id for m in messages if m.urgency is Urgency.SAFETY_URGENT}

    # Which slots a message may take, best first, with the overflow label.
    def allowed(self, msg: TaggedMessage) -> list[tuple[Slot, str]]:
        free = sorted((s for s in self.slots if s.slot_id not in self.taken), key=Slot.sort_key)
        if msg.urgency is Urgency.SAFETY_URGENT:
            same_bay = [s for s in free if s.slot_type == BAY and s.slot_date == self.same_day]
            if same_bay:
                return [(s, "") for s in same_bay]
            same_mobile = [
                s for s in free if s.slot_type == MOBILE and s.slot_date == self.same_day
            ]
            if same_mobile:
                return [(s, OVERFLOW_SAME_DAY_MOBILE) for s in same_mobile]
            later_bay = sorted(
                (s for s in free if s.slot_type == BAY),
                key=lambda s: (s.slot_date, s.slot_start_time, s.slot_id),
            )
            return [(s, OVERFLOW_LATER_BAY) for s in later_bay]

        if msg.urgency is Urgency.SOON:
            types, deadline = SOON_TYPES, self.soon_deadline
        else:
            types = DIGITAL_TYPES if msg.kind == "digital" else PHYSICAL_TYPES
            deadline = self.last_day
        reserve_same_day_bays = bool(self.pending_safety)
        out = []
        for t in types:
            for s in free:
                if s.slot_type != t or s.slot_date > deadline:
                    continue
                if reserve_same_day_bays and s.slot_type == BAY and s.slot_date == self.same_day:
                    continue
                out.append((s, ""))
        return out

    def book(self, message_id: str, slot_id: str, msg: TaggedMessage, by: str) -> BookResult:
        if message_id != msg.message_id:
            return BookResult(False, f"message_id must be {msg.message_id}")
        if msg.message_id in self.bookings:
            return BookResult(False, "message already has a slot")
        slot = self.by_id.get(slot_id)
        if slot is None:
            return BookResult(False, f"unknown slot {slot_id}")
        if slot_id in self.taken:
            return BookResult(False, f"slot {slot_id} is already taken")
        allowed = dict((s.slot_id, label) for s, label in self.allowed(msg))
        if slot_id not in allowed:
            return BookResult(False, self._why_not(msg, slot))
        overflow = allowed[slot_id]
        booking = Booking(
            message=msg,
            slot=slot,
            overflow=overflow,
            booked_by=by,
            needs_review=msg.needs_review or bool(overflow),
            note=OVERFLOW_NOTE if overflow else "",
        )
        self.taken[slot_id] = msg.message_id
        self.bookings[msg.message_id] = booking
        self.pending_safety.discard(msg.message_id)
        return BookResult(True, booking=booking)

    def mark_unbooked(self, msg: TaggedMessage, reason: str) -> Booking:
        booking = Booking(
            message=msg,
            slot=None,
            unbooked_reason=reason,
            needs_review=True,
            note=OVERFLOW_NOTE if msg.urgency is Urgency.SAFETY_URGENT else "",
        )
        self.bookings[msg.message_id] = booking
        self.pending_safety.discard(msg.message_id)
        return booking

    def _why_not(self, msg: TaggedMessage, slot: Slot) -> str:
        if msg.urgency is Urgency.SAFETY_URGENT:
            return "safety_urgent needs a same-day bay, or the overflow slot offered"
        if slot.slot_date > (self.soon_deadline if msg.urgency is Urgency.SOON else self.last_day):
            return f"slot {slot.slot_id} is later than {msg.urgency.value} allows"
        if slot.slot_type == BAY and slot.slot_date == self.same_day and self.pending_safety:
            return "same-day bays are reserved while safety_urgent messages are unbooked"
        return f"slot type {slot.slot_type} does not fit this fault"


# --- Choosing a slot ------------------------------------------------------------
BOOK_SLOT_TOOL = {
    "type": "function",
    "function": {
        "name": "book_slot",
        "description": "Book one service slot for one fault message.",
        "parameters": {
            "type": "object",
            "properties": {
                "message_id": {"type": "string"},
                "slot_id": {"type": "string"},
            },
            "required": ["message_id", "slot_id"],
        },
    },
}

BOOKING_SYSTEM_PROMPT = """\
You book vehicle fault messages into service slots. Call book_slot exactly once.
Choose one slot_id from the candidates given; they already satisfy the booking
rules and are listed best first. Prefer the first candidate unless another one
clearly fits the fault better (for example a longer slot for a complex fault,
or a remote slot for a software issue). Never invent a slot_id.
"""


class BookSlotArgs(BaseModel):
    message_id: str
    slot_id: str


# A chooser returns (slot_id or None, note). It sees the rejection of its
# previous attempt, if any.
Chooser = Callable[[TaggedMessage, list[tuple[Slot, str]], str | None], tuple[str | None, str]]


def first_candidate(msg, candidates, rejection):
    return (candidates[0][0].slot_id if candidates else None), ""


@dataclass
class ModelChooser:
    client: OpenRouterClient
    calls: int = 0

    def __call__(self, msg, candidates, rejection):
        offered = [dict(s.brief(), overflow=label or None) for s, label in candidates]
        user = {"message": msg.brief(), "candidates": offered}
        messages = [
            {"role": "system", "content": BOOKING_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(user)},
        ]
        if rejection:
            messages.append(
                {"role": "user", "content": f"book_slot was rejected: {rejection}. Try again."}
            )
        self.calls += 1
        try:
            reply = self.client.chat(
                {
                    "temperature": 0,
                    "messages": messages,
                    "tools": [BOOK_SLOT_TOOL],
                    "tool_choice": {"type": "function", "function": {"name": "book_slot"}},
                }
            )
        except LLMFatalError:
            raise
        except RuntimeError as exc:
            return None, f"model error: {exc}"
        try:
            call = (reply.get("tool_calls") or [])[0]["function"]
            args = BookSlotArgs.model_validate_json(call["arguments"] or "{}")
        except (IndexError, KeyError, TypeError, ValueError, ValidationError):
            return None, "model did not call book_slot correctly"
        if args.message_id != msg.message_id:
            return None, f"model used message_id {args.message_id}"
        return args.slot_id, ""


def schedule(
    messages: list[TaggedMessage],
    slots: list[Slot],
    chooser: Chooser = first_candidate,
    by: str = "rules",
) -> list[Booking]:
    book = BookingBook(slots)
    book.register(messages)
    for msg in booking_order(messages):
        candidates = book.allowed(msg)[:MAX_CANDIDATES]
        if not candidates:
            book.mark_unbooked(msg, "no allowed slot left this week")
            continue
        rejection: str | None = None
        result: BookResult | None = None
        for _ in range(2):  # one call, plus one retry after a rejection
            slot_id, problem = chooser(msg, candidates, rejection)
            if slot_id is None:
                rejection = problem or "no slot chosen"
                continue
            result = book.book(msg.message_id, slot_id, msg, by)
            if result.ok:
                break
            rejection = result.reason
        if result is None or not result.ok:
            # The model failed twice: the tool books its own first choice.
            fallback = book.book(msg.message_id, candidates[0][0].slot_id, msg, "rules_fallback")
            fallback.booking.needs_review = True
            fallback.booking.note = (fallback.booking.note + f" Model failed: {rejection}").strip()
    return [book.bookings[m.message_id] for m in booking_order(messages)]


# --- Output -------------------------------------------------------------------
def write_schedule(path: Path, bookings: list[Booking]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SCHEDULE_COLUMNS)
        writer.writeheader()
        for b in bookings:
            s = b.slot
            writer.writerow(
                {
                    "message_id": b.message.message_id,
                    "urgency": b.message.urgency.value,
                    "slot_id": s.slot_id if s else "",
                    "slot_date": s.slot_date.isoformat() if s else "",
                    "slot_start_time": s.slot_start_time if s else "",
                    "slot_type": s.slot_type if s else "",
                    "overflow": b.overflow,
                    "unbooked_reason": b.unbooked_reason,
                    "booked_by": b.booked_by,
                    "needs_review": str(b.needs_review).upper(),
                    "note": b.note,
                }
            )


def print_summary(bookings: list[Booking], out: TextIO) -> None:
    p = lambda *a: print(*a, file=out)  # noqa: E731
    booked = [b for b in bookings if b.slot]
    p(f"Messages: {len(bookings)}  booked: {len(booked)}  unbooked: {len(bookings) - len(booked)}")
    for urgency in sorted(Urgency, reverse=True):
        group = [b for b in bookings if b.message.urgency is urgency]
        days = Counter(b.slot.slot_date.strftime("%a %d") for b in group if b.slot)
        p(f"  {urgency.value:<14} {len(group):>3}  by day: {dict(sorted(days.items()))}")
    safety = [b for b in bookings if b.message.urgency is Urgency.SAFETY_URGENT]
    p(
        "safety_urgent: "
        f"{sum(1 for b in safety if b.slot and not b.overflow)} same-day bay, "
        f"{sum(1 for b in safety if b.overflow == OVERFLOW_SAME_DAY_MOBILE)} same-day mobile, "
        f"{sum(1 for b in safety if b.overflow == OVERFLOW_LATER_BAY)} later bay (overflow)"
    )
    p(f"Slot types used: {dict(Counter(b.slot.slot_type for b in booked))}")
    p(f"Booked by: {dict(Counter(b.booked_by for b in booked))}")
    for b in bookings:
        if not b.slot:
            p(f"  UNBOOKED {b.message.message_id} ({b.message.urgency.value}): {b.unbooked_reason}")


def run(
    tagged_path: Path,
    slots_path: Path,
    output_path: Path,
    *,
    chooser: Chooser = first_candidate,
    by: str = "rules",
    expected_rows: int | None = 300,
    out: TextIO = sys.stdout,
) -> list[Booking]:
    messages = load_tagged(tagged_path)
    if expected_rows is not None and len(messages) != expected_rows:
        raise SystemExit(f"Expected {expected_rows} tagged messages, found {len(messages)}.")
    slots = load_slots(slots_path)
    bookings = schedule(messages, slots, chooser, by)

    ids = [b.slot.slot_id for b in bookings if b.slot]
    assert len(bookings) == len(messages), "message count changed"
    assert len({b.message.message_id for b in bookings}) == len(bookings), "duplicate message"
    assert len(ids) == len(set(ids)), "a slot was booked twice"
    write_schedule(output_path, bookings)
    with output_path.open(encoding="utf-8", newline="") as fh:
        written = sum(1 for _ in csv.DictReader(fh))
    assert written == len(messages), f"wrote {written} rows, expected {len(messages)}"
    print(f"Rows: {len(messages)} in, {written} out", file=out)
    print_summary(bookings, out)
    return bookings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m urgency_triage.booking", description=__doc__)
    parser.add_argument("tagged", type=Path)
    parser.add_argument("slots", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--llm", action="store_true", help="let the model pick via book_slot")
    parser.add_argument("--expected-rows", type=int, default=300)
    args = parser.parse_args(argv)

    chooser: Chooser = first_candidate
    by = "rules"
    if args.llm:
        load_dotenv()
        try:
            chooser = ModelChooser(OpenRouterClient.from_env())
        except LLMConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        by = "model"
    run(
        args.tagged,
        args.slots,
        args.output,
        chooser=chooser,
        by=by,
        expected_rows=args.expected_rows or None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
