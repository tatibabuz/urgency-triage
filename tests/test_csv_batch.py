"""Assertions on the 16 November 2026 overnight batch.

The hand_checked_safety_fault column is NOT used as ground truth; disagreements
with it are printed in the terminal summary (see conftest.py).
"""

from __future__ import annotations

import pytest

from urgency_triage import Urgency

S, R = Urgency.SAFETY_URGENT, Urgency.ROUTINE

NONE_CODE_SAFETY_URGENT = [
    "MSG-10002",
    "MSG-10006",
    "MSG-10112",
    "MSG-10176",
    "MSG-10185",
    "MSG-10170",
    "MSG-10230",
    "MSG-10219",
    "MSG-10278",
    "MSG-10245",
    "MSG-10299",
    "MSG-10149",
]
SUSPENSION_CLUNK_ROUTINE = ["MSG-10074", "MSG-10095", "MSG-10192", "MSG-10283"]
PANICKY_WIPER_ROUTINE = ["MSG-10252", "MSG-10166"]
# Notes that are cut off mid-sentence (or say the note was cut off).
TRUNCATED = [
    "MSG-10021",
    "MSG-10049",
    "MSG-10102",
    "MSG-10158",
    "MSG-10200",
    "MSG-10216",
    "MSG-10226",
    "MSG-10241",
    "MSG-10250",
    "MSG-10263",
    "MSG-10274",
    "MSG-10297",
]


def test_every_abs_brk_epas_row_is_safety_urgent(batch):
    rows = [
        (mid, res)
        for mid, (row, res) in batch.items()
        if row["vehicle_alert_code"].startswith(("ABS_", "BRK_", "EPAS_"))
    ]
    assert rows, "expected brake/steering coded rows in the batch"
    wrong = [mid for mid, res in rows if res.urgency is not S]
    assert not wrong, f"not safety_urgent: {wrong}"


@pytest.mark.parametrize("message_id", NONE_CODE_SAFETY_URGENT)
def test_none_code_rows_are_safety_urgent(batch, message_id):
    row, result = batch[message_id]
    assert row["vehicle_alert_code"] == "NONE"
    assert result.urgency is S, result.matched_rules


def test_calm_brake_warning_msg_10100(batch):
    row, result = batch["MSG-10100"]
    assert row["vehicle_alert_code"] == "BRK_w003"
    assert result.urgency is S


@pytest.mark.parametrize("message_id", PANICKY_WIPER_ROUTINE)
def test_panicky_wiper_rows_are_routine(batch, message_id):
    assert batch[message_id][1].urgency is R, batch[message_id][1].matched_rules


@pytest.mark.parametrize("message_id", SUSPENSION_CLUNK_ROUTINE)
def test_suspension_clunk_with_normal_brakes_is_routine(batch, message_id):
    assert batch[message_id][1].urgency is R, batch[message_id][1].matched_rules


@pytest.mark.parametrize("message_id", TRUNCATED)
def test_truncated_rows_need_review(batch, message_id):
    assert batch[message_id][1].needs_review


@pytest.mark.parametrize("message_id", ["MSG-10226", "MSG-10274"])
def test_truncated_pull_rows_stay_safety_urgent(batch, message_id):
    assert batch[message_id][1].urgency is S


def test_every_esp_w003_row_is_safety_urgent(batch):
    rows = [
        (mid, res) for mid, (row, res) in batch.items() if row["vehicle_alert_code"] == "ESP_w003"
    ]
    assert rows
    assert not [mid for mid, res in rows if res.urgency is not S]


@pytest.mark.parametrize(
    ("message_id", "code"),
    [("MSG-10009", "EPAS_w202"), ("MSG-10016", "ESP_w003")],
)
def test_self_recovered_safety_codes_are_safety_urgent(batch, message_id, code):
    # 10009: steering went heavy then loosened up; 10016: warning went out by itself.
    row, result = batch[message_id]
    assert row["vehicle_alert_code"] == code
    assert result.urgency is S


@pytest.mark.parametrize(
    "message_id", ["MSG-10100", "MSG-10002", "MSG-10050", "MSG-10153", "MSG-10286"]
)
def test_calm_safety_messages_are_safety_urgent(batch, message_id):
    assert batch[message_id][1].urgency is S, batch[message_id][1].matched_rules


def test_truncated_abs_row_msg_10297(batch):
    row, result = batch["MSG-10297"]
    assert row["vehicle_alert_code"] == "ABS_w002"
    assert result.urgency is S
    assert result.needs_review


def test_truncated_routine_row_msg_10021(batch):
    result = batch["MSG-10021"][1]
    assert result.urgency is R
    assert result.needs_review


def test_msg_10298_is_complete_not_truncated(batch):
    # 10298 was once mislabelled as truncated; the truncated ABS row is 10297.
    assert not batch["MSG-10298"][1].needs_review


@pytest.mark.parametrize("message_id", ["MSG-10001", "MSG-10166", "MSG-10252"])
def test_wiper_streak_rows_stay_routine(batch, message_id):
    assert batch[message_id][1].urgency is R, batch[message_id][1].matched_rules


def test_triage_is_deterministic(batch_rows):
    from urgency_triage import FaultMessage, triage

    first = [triage(FaultMessage(**r)).model_dump() for r in batch_rows]
    second = [triage(FaultMessage(**r)).model_dump() for r in batch_rows]
    assert first == second
