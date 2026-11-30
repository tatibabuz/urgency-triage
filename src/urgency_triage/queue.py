"""Morning fault queue: ordering and paste-box logic (no UI).

The Streamlit page (app.py) is a thin layer over this module, so the queue
can be tested without a browser and can never drift from the rules or the
booking tool: both are imported, not copied.

Ordering
- safety_urgent, then soon, then routine.
- Inside safety_urgent, overflow cases (no same-day bay) come first: they
  still need a same-day call and do-not-drive advice this morning.
- Otherwise oldest received_at first; ties break on message_id. Tone never
  moves a message.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .booking import BookingBook, Slot, TaggedMessage, load_slots
from .models import FaultMessage, FixPath, Urgency, fix_path_for
from .rules import triage

ROOT = Path(__file__).resolve().parents[2]
TAGGED_CSV = ROOT / "triage_llm.csv"
SCHEDULE_CSV = ROOT / "schedule.csv"
SLOTS_CSV = ROOT / "data" / "open_service_slots_2026-11-16_to_21.csv"

ALERT_CODES = [
    "NONE",
    "ABS_w002",
    "BRK_w003",
    "BRK_a001",
    "EPAS_w202",
    "EPAS_a191",
    "ESP_w003",
    "HVAC_w003",
    "UI_a004",
    "CP_a004",
    "WIP_w001",
]


@dataclass
class QueueItem:
    message_id: str
    urgency: Urgency
    received_at: str
    alert_code: str
    rules: list[str]
    evidence: str
    fix_path: FixPath
    needs_review: bool
    slot_id: str = ""
    slot_date: str = ""
    slot_start_time: str = ""
    slot_type: str = ""
    overflow: str = ""
    note: str = ""
    pasted: bool = False
    review_reasons: list[str] = field(default_factory=list)

    def sort_key(self) -> tuple:
        overflow_first = 0 if (self.urgency is Urgency.SAFETY_URGENT and self.overflow) else 1
        return (-self.urgency.rank, overflow_first, self.received_at, self.message_id)

    @property
    def slot_label(self) -> str:
        if not self.slot_id:
            return "unbooked"
        day = date.fromisoformat(self.slot_date).strftime("%a %d %b")
        return f"{day} {self.slot_start_time} · {self.slot_type.replace('_', ' ')}"


def order_queue(items: list[QueueItem]) -> list[QueueItem]:
    return sorted(items, key=QueueItem.sort_key)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_queue(
    tagged_path: Path = TAGGED_CSV, schedule_path: Path = SCHEDULE_CSV
) -> list[QueueItem]:
    schedule = {r["message_id"]: r for r in _read(schedule_path)}
    items = []
    for r in _read(tagged_path):
        matched = json.loads(r.get("matched_rules") or "[]")
        raised = [m for m in matched if m["urgency"] != "routine"]
        s = schedule.get(r["message_id"], {})
        items.append(
            QueueItem(
                message_id=r["message_id"],
                urgency=Urgency(r["urgency"]),
                received_at=r.get("received_at", ""),
                alert_code=r.get("vehicle_alert_code", ""),
                rules=[m["rule"] for m in raised],
                evidence=(raised or matched or [{"evidence": ""}])[0]["evidence"],
                fix_path=FixPath.model_validate_json(r["fix_path"]),
                needs_review=(s.get("needs_review") or r.get("needs_review", "")).upper() == "TRUE",
                slot_id=s.get("slot_id", ""),
                slot_date=s.get("slot_date", ""),
                slot_start_time=s.get("slot_start_time", ""),
                slot_type=s.get("slot_type", ""),
                overflow=s.get("overflow", ""),
                note=s.get("note", ""),
            )
        )
    return order_queue(items)


def free_slots(queue: list[QueueItem], slots_path: Path = SLOTS_CSV) -> list[Slot]:
    taken = {i.slot_id for i in queue if i.slot_id}
    return [s for s in load_slots(slots_path) if s.slot_id not in taken]


def triage_pasted(
    text: str,
    *,
    alert_code: str = "NONE",
    subject: str = "",
    message_id: str = "PASTED-1",
    received_at: str = "9999-12-31T23:59",
    all_slots: list[Slot],
    taken: set[str],
) -> QueueItem:
    """Tag a pasted message with the same rules and preview a slot.

    The preview uses the booking tool on the slots that are still free; it
    never changes the real schedule. received_at defaults to "now" (after
    every overnight message), so a pasted message sorts last in its tag.
    """
    msg = FaultMessage(
        message_id=message_id,
        channel="paste",
        vehicle_alert_code=alert_code or "NONE",
        message_subject=subject or "(pasted)",
        message_text=text,
        service_center="(not given)",
    )
    result = triage(msg)
    tagged = TaggedMessage(
        message_id=message_id,
        urgency=result.urgency,
        received_at=received_at,
        alert_code=msg.vehicle_alert_code,
        evidence=tuple(m.evidence for m in result.matched_rules),
        needs_review=result.needs_review,
    )
    book = BookingBook(all_slots)
    book.taken = {sid: "existing" for sid in taken}
    candidates = book.allowed(tagged)
    raised = [m for m in result.matched_rules if m.urgency > Urgency.ROUTINE]
    item = QueueItem(
        message_id=message_id,
        urgency=result.urgency,
        received_at=received_at,
        alert_code=msg.vehicle_alert_code,
        rules=[m.rule for m in raised],
        evidence=next((m.evidence for m in (raised or result.matched_rules)), ""),
        fix_path=fix_path_for(result.urgency),
        needs_review=result.needs_review,
        pasted=True,
        review_reasons=list(result.review_reasons),
    )
    if candidates:
        slot, overflow = candidates[0]
        item.slot_id = slot.slot_id
        item.slot_date = slot.slot_date.isoformat()
        item.slot_start_time = slot.slot_start_time
        item.slot_type = slot.slot_type
        item.overflow = overflow
        if overflow:
            item.needs_review = True
            item.note = "Same-day call: do not drive until inspected; tow if needed."
    else:
        item.needs_review = True
        item.note = "No allowed slot left this week."
    return item
