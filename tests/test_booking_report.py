"""Booking tool and safety-check report tests. Model calls are mocked."""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import pytest

from urgency_triage import Urgency
from urgency_triage.booking import (
    BAY,
    CALLBACK,
    MOBILE,
    OVERFLOW_LATER_BAY,
    OVERFLOW_SAME_DAY_MOBILE,
    REMOTE,
    BookingBook,
    ModelChooser,
    Slot,
    TaggedMessage,
    booking_order,
    schedule,
)
from urgency_triage.booking import run as run_booking
from urgency_triage.llm import OpenRouterClient
from urgency_triage.report import compare, render

ROOT = Path(__file__).resolve().parents[1]
SLOTS_CSV = ROOT / "data" / "open_service_slots_2026-11-16_to_21.csv"
TAGGED_CSV = ROOT / "triage_llm.csv"

S, N, R = Urgency.SAFETY_URGENT, Urgency.SOON, Urgency.ROUTINE
MON, TUE, WED, THU, SAT = (date(2026, 11, d) for d in (16, 17, 18, 19, 21))


def slot(sid, day, kind, time="09:00"):
    return Slot(
        slot_id=sid,
        slot_date=day,
        slot_start_time=time,
        duration_minutes=60,
        slot_type=kind,
        bay_id="BAY-01",
        technician_id="TECH-01",
        status="open",
    )


def tm(mid, urgency, evidence="", received="2026-11-15T20:00:00", code="NONE"):
    return TaggedMessage(
        message_id=mid,
        urgency=urgency,
        received_at=received,
        alert_code=code,
        evidence=(evidence,) if evidence else (),
        needs_review=False,
    )


# --- order and classification ---------------------------------------------------
def test_booking_order_is_urgency_then_oldest():
    msgs = [
        tm("r1", R, received="2026-11-15T18:00:00"),
        tm("s2", S, received="2026-11-16T06:00:00"),
        tm("n1", N, received="2026-11-15T19:00:00"),
        tm("s1", S, received="2026-11-15T21:00:00"),
    ]
    assert [m.message_id for m in booking_order(msgs)] == ["s1", "s2", "n1", "r1"]


@pytest.mark.parametrize(
    ("evidence", "kind"),
    [
        ("The app keeps asking me to log in.", "digital"),
        ("The touchscreen rebooted twice.", "digital"),
        ("Range dropped overnight.", "digital"),
        ("The charge port will not latch.", "physical"),
        ("Rattle from the dashboard.", "physical"),
        ("Cabin heat is slow to warm up.", "physical"),
    ],
)
def test_routine_fault_kind(evidence, kind):
    assert tm("x", R, evidence).kind == kind


# --- the booking tool enforces the rules -----------------------------------------
def make_book(slots, msgs):
    book = BookingBook(slots)
    book.register(msgs)
    return book


def test_one_message_per_slot_and_one_slot_per_message():
    slots = [slot("A", MON, BAY), slot("B", MON, BAY)]
    s1, s2 = tm("s1", S), tm("s2", S)
    book = make_book(slots, [s1, s2])
    assert book.book("s1", "A", s1, "t").ok
    again = book.book("s2", "A", s2, "t")
    assert not again.ok and "already taken" in again.reason
    twice = book.book("s1", "B", s1, "t")
    assert not twice.ok and "already has a slot" in twice.reason


def test_wrong_message_id_and_unknown_slot_rejected():
    s1 = tm("s1", S)
    book = make_book([slot("A", MON, BAY)], [s1])
    assert "message_id must be" in book.book("other", "A", s1, "t").reason
    assert "unknown slot" in book.book("s1", "ZZZ", s1, "t").reason


def test_safety_needs_same_day_bay_when_one_is_free():
    s1 = tm("s1", S)
    book = make_book([slot("A", MON, BAY), slot("B", TUE, BAY), slot("M", MON, MOBILE)], [s1])
    assert not book.book("s1", "B", s1, "t").ok
    assert not book.book("s1", "M", s1, "t").ok
    result = book.book("s1", "A", s1, "t")
    assert result.ok and result.booking.overflow == ""


def test_safety_overflow_same_day_mobile_then_later_bay():
    msgs = [tm(f"s{i}", S, received=f"2026-11-15T2{i}:00:00") for i in range(3)]
    slots = [slot("A", MON, BAY), slot("M", MON, MOBILE), slot("B", TUE, BAY)]
    bookings = schedule(msgs, slots)
    assert [(b.slot.slot_id, b.overflow) for b in bookings] == [
        ("A", ""),
        ("M", OVERFLOW_SAME_DAY_MOBILE),
        ("B", OVERFLOW_LATER_BAY),
    ]
    for b in bookings[1:]:
        assert b.needs_review and "do not drive" in b.note


def test_soon_must_be_within_three_business_days():
    n1 = tm("n1", N, "Wiper stops mid sweep.")
    book = make_book(
        [slot("C", MON, CALLBACK), slot("T", THU, MOBILE), slot("W", WED, MOBILE)], [n1]
    )
    late = book.book("n1", "T", n1, "t")
    assert not late.ok and "later than soon allows" in late.reason
    assert book.book("n1", "W", n1, "t").ok


def test_routine_cannot_take_same_day_bay_while_safety_is_unbooked():
    s1, r1 = tm("s1", S), tm("r1", R, "Rattle from the dash.")
    book = make_book([slot("A", MON, BAY), slot("B", TUE, BAY)], [s1, r1])
    blocked = book.book("r1", "A", r1, "t")
    assert not blocked.ok and "reserved" in blocked.reason
    assert book.book("s1", "A", s1, "t").ok


def test_digital_routine_prefers_remote_then_callback_and_saturday_last():
    r1 = tm("r1", R, "The app keeps asking me to log in.")
    slots = [
        slot("BAY", TUE, BAY),
        slot("CB", TUE, CALLBACK),
        slot("SATREM", SAT, REMOTE),
        slot("REM", THU, REMOTE),
    ]
    book = make_book(slots, [r1])
    assert [s.slot_id for s, _ in book.allowed(r1)] == ["REM", "SATREM", "CB", "BAY"]


def test_physical_routine_never_offered_remote_or_callback():
    r1 = tm("r1", R, "The charge port will not latch.")
    book = make_book([slot("REM", TUE, REMOTE), slot("CB", TUE, CALLBACK)], [r1])
    assert book.allowed(r1) == []
    [b] = schedule([r1], [slot("REM", TUE, REMOTE)])
    assert b.slot is None and b.unbooked_reason


# --- the model chooser (mocked HTTP) ---------------------------------------------
def tool_reply(message_id, slot_id):
    call = {"function": {"name": "book_slot", "arguments": json.dumps(
        {"message_id": message_id, "slot_id": slot_id})}}  # fmt: skip
    return json.dumps({"choices": [{"message": {"content": None, "tool_calls": [call]}}]})


class ScriptedTransport:
    def __init__(self, replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, url, headers, body):
        self.bodies.append(json.loads(body))
        return 200, self.replies.pop(0), {}


def model_chooser(transport):
    client = OpenRouterClient(
        api_key="dummy",
        model="test/model",
        transport=transport,
        min_interval=0,
        sleep=lambda s: None,
    )
    return ModelChooser(client)


def test_model_books_through_tool_once_per_message():
    msgs = [tm("s1", S, "Brake pedal feels soft."), tm("r1", R, "Rattle from the dash.")]
    slots = [slot("A", MON, BAY), slot("B", TUE, BAY), slot("M2", TUE, MOBILE)]
    t = ScriptedTransport([tool_reply("s1", "A"), tool_reply("r1", "B")])
    bookings = schedule(msgs, slots, model_chooser(t), by="model")
    assert [(b.message.message_id, b.slot.slot_id, b.booked_by) for b in bookings] == [
        ("s1", "A", "model"),
        ("r1", "B", "model"),
    ]
    assert len(t.bodies) == 2
    body = t.bodies[0]
    assert body["tools"][0]["function"]["name"] == "book_slot"
    sent = json.loads(body["messages"][1]["content"])
    assert set(sent["message"]) == {"message_id", "urgency", "alert_code", "fault_kind", "evidence"}
    assert [c["slot_id"] for c in sent["candidates"]] == ["A"]  # only allowed slots offered


def test_rejected_choice_is_retried_once_with_reason():
    s1 = tm("s1", S)
    t = ScriptedTransport([tool_reply("s1", "B"), tool_reply("s1", "A")])
    [b] = schedule([s1], [slot("A", MON, BAY), slot("B", TUE, BAY)], model_chooser(t), "model")
    assert b.slot.slot_id == "A" and b.booked_by == "model"
    assert "rejected" in t.bodies[1]["messages"][-1]["content"]


def test_model_failing_twice_falls_back_to_rules_and_flags_review():
    s1 = tm("s1", S)
    bad = json.dumps({"choices": [{"message": {"content": "I think slot A"}}]})
    t = ScriptedTransport([bad, bad])
    [b] = schedule([s1], [slot("A", MON, BAY)], model_chooser(t), "model")
    assert b.slot.slot_id == "A"
    assert b.booked_by == "rules_fallback" and b.needs_review
    assert "Model failed" in b.note


# --- real data (in the repo) ---------------------------------------------------------
@pytest.fixture(scope="module")
def real_schedule(tmp_path_factory):
    out = tmp_path_factory.mktemp("sched") / "schedule.csv"
    bookings = run_booking(TAGGED_CSV, SLOTS_CSV, out, out=io.StringIO())
    return bookings, out


def test_real_schedule_books_all_300_without_repeats(real_schedule):
    bookings, _ = real_schedule
    assert len(bookings) == 300
    ids = [b.slot.slot_id for b in bookings if b.slot]
    assert len(ids) == len(set(ids)) == 300


def test_real_schedule_respects_deadlines(real_schedule):
    bookings, _ = real_schedule
    for b in bookings:
        u, s = b.message.urgency, b.slot
        if u is S and not b.overflow:
            assert s.slot_date == MON and s.slot_type == BAY
        if u is S and b.overflow == OVERFLOW_SAME_DAY_MOBILE:
            assert s.slot_date == MON and s.slot_type == MOBILE
        if u is S and b.overflow == OVERFLOW_LATER_BAY:
            assert s.slot_type == BAY
        if u is N:
            assert s.slot_date <= WED
        if u is R:
            assert not (s.slot_date == MON and s.slot_type == BAY)


def test_real_schedule_monday_bays_all_go_to_safety(real_schedule):
    bookings, _ = real_schedule
    monday_bays = [b for b in bookings if b.slot.slot_date == MON and b.slot.slot_type == BAY]
    assert monday_bays and all(b.message.urgency is S for b in monday_bays)


# --- safety check report ---------------------------------------------------------------
def tagged_row(mid, urgency, hand="TRUE", hand_safety="TRUE"):
    return {
        "message_id": mid,
        "vehicle_alert_code": "NONE",
        "urgency": urgency,
        "matched_rules": json.dumps([{"rule": "soft_pedal", "urgency": urgency, "evidence": "e"}]),
        "hand_checked": hand,
        "hand_checked_safety_fault": hand_safety,
    }


def sched_row(mid, urgency, slot_type="service_center_bay", overflow="", note=""):
    return {
        "message_id": mid,
        "urgency": urgency,
        "slot_id": f"SL-{mid}",
        "slot_date": "2026-11-16",
        "slot_start_time": "09:00",
        "slot_type": slot_type,
        "overflow": overflow,
        "note": note,
    }


def test_report_splits_missed_from_extra_and_ignores_unchecked():
    tagged = [
        tagged_row("both", "safety_urgent"),
        tagged_row("missed", "routine"),
        tagged_row("extra", "safety_urgent", hand_safety="FALSE"),
        tagged_row("neither", "routine", hand_safety="FALSE"),
        tagged_row("unchecked", "safety_urgent", hand="FALSE", hand_safety="FALSE"),
    ]
    sched = [sched_row(r["message_id"], r["urgency"]) for r in tagged]
    c = compare(tagged, sched, expected=4)
    assert [r["message_id"] for r in c.missed] == ["missed"]
    assert [r["message_id"] for r in c.extra] == ["extra"]
    assert [r["message_id"] for r in c.unchecked_safety] == ["unchecked"]
    assert [r["message_id"] for r, _ in c.booking_problems] == ["missed"]
    text = render(c)
    assert "**Missed faults**" in text and "| missed |" in text


def test_report_flags_overflow_without_do_not_drive_note():
    tagged = [tagged_row("a", "safety_urgent"), tagged_row("b", "safety_urgent")]
    sched = [
        sched_row("a", "safety_urgent", overflow="later_bay", note=""),
        sched_row("b", "safety_urgent", overflow="later_bay", note="Same-day call: do not drive"),
    ]
    c = compare(tagged, sched, expected=2)
    assert [(r["message_id"], why) for r, why in c.booking_problems] == [
        ("a", "overflow without same-day call / do-not-drive note")
    ]


def test_report_fails_unless_exactly_60_hand_checked():
    with pytest.raises(SystemExit, match="Expected 60"):
        compare([tagged_row("a", "safety_urgent")], [])


def test_real_report_has_no_missed_faults(real_schedule):
    import csv

    _, out = real_schedule
    with TAGGED_CSV.open(encoding="utf-8") as fh:
        tagged = list(csv.DictReader(fh))
    with out.open(encoding="utf-8") as fh:
        sched = list(csv.DictReader(fh))
    c = compare(tagged, sched)
    assert len(c.hand) == 60
    assert not c.missed and not c.booking_problems
