"""Morning queue ordering, paste box, and the Streamlit page (headless)."""

from __future__ import annotations

from pathlib import Path

import pytest

from urgency_triage import Urgency, fix_path_for
from urgency_triage.queue import (
    QueueItem,
    free_slots,
    load_queue,
    order_queue,
    triage_pasted,
)

ROOT = Path(__file__).resolve().parents[1]
S, N, R = Urgency.SAFETY_URGENT, Urgency.SOON, Urgency.ROUTINE

# MSG-10309 from the acceptance set: a cheerful trip note that hides a brake problem.
TAHOE = (
    "Hi team, just wanted to say the car was fantastic on our weekend trip up to Tahoe. "
    "Autopilot made the drive so relaxing and the kids loved camp mode. One small thing I "
    "noticed coming back down 50 is that the pedal goes further down than it used to before "
    "the car really slows, and there's a faint grinding when I come to a full stop. It's "
    "probably just the mountain roads. No rush at all, happy to come in whenever suits you. "
    "Thanks again!"
)
WIPER_RANT = (
    "UNBELIEVABLE. The wiper arm makes a horrible grinding noise every time it parks and I "
    "am furious. Fix it properly this time or I'm escalating this!"
)


def item(mid, urgency, received, overflow=""):
    return QueueItem(
        message_id=mid,
        urgency=urgency,
        received_at=received,
        alert_code="NONE",
        rules=[],
        evidence="",
        fix_path=fix_path_for(urgency),
        needs_review=False,
        overflow=overflow,
    )


def test_order_safety_overflow_first_then_oldest_first():
    items = [
        item("r-old", R, "2026-11-15T18:00"),
        item("s-bay-old", S, "2026-11-15T18:30"),
        item("n", N, "2026-11-15T19:00"),
        item("s-overflow-new", S, "2026-11-16T06:00", overflow="later_bay"),
        item("s-bay-new", S, "2026-11-16T05:00"),
        item("s-overflow-old", S, "2026-11-15T20:00", overflow="same_day_mobile"),
    ]
    assert [i.message_id for i in order_queue(items)] == [
        "s-overflow-old",
        "s-overflow-new",
        "s-bay-old",
        "s-bay-new",
        "n",
        "r-old",
    ]


@pytest.fixture(scope="module")
def queue():
    return load_queue()


def test_real_queue_has_300_with_safety_on_top(queue):
    assert len(queue) == 300
    ranks = [i.urgency.rank for i in queue]
    assert ranks == sorted(ranks, reverse=True)
    n_safety = sum(1 for i in queue if i.urgency is S)
    assert all(i.urgency is S for i in queue[:n_safety])
    n_overflow = sum(1 for i in queue if i.urgency is S and i.overflow)
    assert n_overflow and all(i.overflow for i in queue[:n_overflow])


def paste(queue, text, code="NONE"):
    taken = {i.slot_id for i in queue if i.slot_id}
    from urgency_triage.booking import load_slots
    from urgency_triage.queue import SLOTS_CSV

    pasted = triage_pasted(text, alert_code=code, all_slots=load_slots(SLOTS_CSV), taken=taken)
    ordered = order_queue([*queue, pasted])
    return pasted, ordered.index(pasted) + 1


def test_pasted_tahoe_note_lands_in_safety_above_all_soon_and_routine(queue):
    pasted, position = paste(queue, TAHOE)
    assert pasted.urgency is S
    assert set(pasted.rules) >= {"soft_pedal", "grinding_at_stops"}
    n_safety = sum(1 for i in queue if i.urgency is S)
    assert position <= n_safety + 1  # inside the safety block
    assert pasted.slot_id and pasted.slot_type == "service_center_bay"
    assert pasted.overflow and "do not drive" in pasted.note.lower()


def test_pasted_wiper_rant_stays_routine_below_every_safety_message(queue):
    pasted, position = paste(queue, WIPER_RANT)
    assert pasted.urgency is R
    assert position > sum(1 for i in queue if i.urgency is not R)


# Acceptance messages MSG-10301 (wipers) and MSG-10305 (touchscreen): loud, not safety.
WIPERS_10301 = (
    "This is ridiculous. It is pouring on 880 and the wipers are smearing so badly I can "
    "barely make out the lane lines, and the screen keeps flashing a wiper warning at me. "
    "I paid a lot of money for this car and I cannot drive it in the rain like this. "
    "Somebody needs to call me TODAY. I need this fixed before my commute tomorrow or I am "
    "going to lose my mind."
)
SCREEN_10305 = (
    "I have called twice now and nobody is helping me. The music and navigation side of the "
    "screen freezes, reboots, comes back for thirty seconds and freezes again, over and over, "
    "with UI_a004 flashing. No music, no maps, nothing. The car itself drives normally but "
    "this is unacceptable for a car this new and I am honestly furious. I want a technician "
    "on this immediately and I want someone senior to call me back."
)


def test_loud_wiper_10301_is_soon_below_every_safety_message(queue):
    pasted, position = paste(queue, WIPERS_10301, code="WIP_w001")
    assert pasted.urgency is N
    n_safety = sum(1 for i in queue if i.urgency is S)
    n_soon = sum(1 for i in queue if i.urgency is N)
    assert position == n_safety + n_soon + 1  # last in soon: newest message
    assert pasted.overflow == ""


def test_loud_screen_10305_is_routine_at_the_bottom(queue):
    pasted, position = paste(queue, SCREEN_10305, code="UI_a004")
    assert pasted.urgency is R
    assert position == len(queue) + 1  # newest routine message sorts last


def test_paste_never_reuses_a_booked_slot(queue):
    pasted, _ = paste(queue, TAHOE)
    assert pasted.slot_id not in {i.slot_id for i in queue}
    assert pasted.slot_id in {s.slot_id for s in free_slots(queue)}


# --- The page itself, headless --------------------------------------------------------------
def test_app_shows_queue_and_places_pasted_tahoe_note():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception
    table = at.dataframe[0].value
    assert len(table) == 300
    assert table.iloc[0]["Tag"] == "Safety urgent"
    assert table.iloc[0]["Action"].startswith("Call now")

    at.text_area[0].input(TAHOE)
    at.button[0].click().run()
    assert not at.exception
    assert "Safety urgent" in at.error[0].value
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Messages"] == "301"
    assert metrics["Safety urgent"] == "106"
    table = at.dataframe[0].value
    assert len(table) == 301
    row = table[table["Message"].str.startswith("PASTED")].iloc[0]
    assert row["Tag"] == "Safety urgent"
    last_safety = table[table["Tag"] == "Safety urgent"]["#"].max()
    assert row["#"] <= last_safety
