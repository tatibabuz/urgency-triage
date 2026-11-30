"""Rule unit tests on synthetic messages (no CSV needed)."""

from __future__ import annotations

import pytest

from urgency_triage import FaultMessage, Urgency, triage


def msg(text: str, code: str = "NONE", subject: str = "subject") -> FaultMessage:
    return FaultMessage(
        message_id="T-1",
        channel="email",
        vehicle_alert_code=code,
        message_subject=subject,
        message_text=text,
        service_center="Test Service Center",
    )


S, N, R = Urgency.SAFETY_URGENT, Urgency.SOON, Urgency.ROUTINE


@pytest.mark.parametrize("code", ["ABS_w002", "BRK_w003", "BRK_a001", "EPAS_w202", "EPAS_a191"])
def test_brake_and_steering_codes_are_safety_urgent(code):
    assert triage(msg("Light came on. Car drives fine.", code)).urgency is S


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Stability warning came on and the car felt unsettled.", S),
        ("Stability warning came on and the car slid wide.", S),
        ("The stability light was flashing on the bend.", S),
        ("The stability light came on and stayed on.", S),
        ("Stability warning came on once on a wet road and went off.", N),
        # Only the exact spec wording escalates (decided 2026-11-30).
        ("The stability warning flashed up on a wet bend and the car felt fine.", N),
        ("The stability warning stayed lit for a while.", N),
    ],
)
def test_esp_w003_handling(text, expected):
    assert triage(msg(text, "ESP_w003")).urgency is expected


@pytest.mark.parametrize("code", ["HVAC_w003", "UI_a004", "CP_a004", "WIP_w001"])
def test_comfort_codes_are_routine_alone(code):
    assert triage(msg("It is a bit annoying.", code)).urgency is R


def test_comfort_code_does_not_cap_other_rules():
    result = triage(msg("The brake pedal feels spongy since Monday.", "HVAC_w003"))
    assert result.urgency is S


@pytest.mark.parametrize(
    "text",
    [
        "The brake pedal feels soft.",
        "Pedal feels spongy after the descent.",
        "The pedal sinks a little further at the lights.",
        "The pedal goes long before it bites.",
        "My pedal went to the floor once.",
        "The pedal needs more travel than it used to.",
    ],
)
def test_soft_pedal_with_no_code_is_safety_urgent(text):
    assert triage(msg(text)).urgency is S


@pytest.mark.parametrize(
    "text",
    [
        "The car tugs to the left when I stop.",
        "When I brake hard the car drifts to the right.",
        "It pulls slightly to one side when slowing down.",
        "There is a grinding through the pedal at the lights.",
        "Grinding from the front wheels when stopped at lights.",
    ],
)
def test_pull_drift_or_grinding_when_braking(text):
    assert triage(msg(text)).urgency is S


@pytest.mark.parametrize(
    "text",
    [
        "The steering feels heavy at parking speed.",
        "Steering is stiff on turns.",
        "The steering feels loose on the motorway.",
        "The steering wheel wobbles at highway speed.",
        "The wheel starts to shimmy at 110.",
        "The car pulls to the right on a straight road.",
    ],
)
def test_steering_symptoms(text):
    assert triage(msg(text)).urgency is S


def test_worsening_brake_symptom_is_recorded():
    result = triage(msg("The brake pedal feels soft and it is getting worse each week."))
    assert result.urgency is S
    assert "worsening_brake_steering_stability" in {m.rule for m in result.matched_rules}


@pytest.mark.parametrize(
    "text",
    [
        "Brake check please before it gets worse.",
        "The knock is not getting worse and the brakes are fine.",
    ],
)
def test_hypothetical_or_negated_worsening_does_not_fire(text):
    rules = {m.rule for m in triage(msg(text)).matched_rules}
    assert "worsening_brake_steering_stability" not in rules


@pytest.mark.parametrize(
    "text",
    [
        "Clunk from the rear over speed bumps. Brakes and steering feel normal.",
        "Charge port will not latch.",
        "The touchscreen rebooted twice.",
        "Cabin heat is slow to warm up.",
        "Range dropped overnight in the cold.",
        "Rattle from the dashboard on rough roads.",
        "The wiper arm makes a grinding noise when it parks.",
    ],
)
def test_everything_else_is_routine(text):
    assert triage(msg(text)).urgency is R


@pytest.mark.parametrize(
    "text",
    [
        "The wiper stops mid sweep and rests on the glass.",
        "Wipers stopped halfway across the glass.",
        "The wiper leaves a streak across my view when it rains.",
        "Driver wiper is skipping and leaves a streak in the rain.",
    ],
)
def test_wiper_visibility_is_soon(text):
    assert triage(msg(text)).urgency is N


def test_wiper_streak_without_rain_is_routine():
    assert triage(msg("The blade leaves a streak across my view when dry.")).urgency is R


@pytest.mark.parametrize(
    "text",
    [
        "Driver side wiper leaves a big streak across my eyeline since the storm.",
        "Driver side wiper streaks across my view since the rain started.",
    ],
)
def test_wiper_streak_onset_wording_is_routine(text):
    # Decided 2026-11-30: "since the storm/rain" only says when it began,
    # not that visibility is lost while raining, so it stays routine.
    assert triage(msg(text)).urgency is R


# --- Tone must not affect urgency ---------------------------------------------
CALM_PREFIX = "Hi there, hope your week is going well. No rush at all. "
CALM_SUFFIX = " Sorry to bother you, happy to wait for whatever slot suits you. Thanks!"
PANIC_PREFIX = "URGENT!!! I am terrified, this is an emergency. "
PANIC_SUFFIX = " It sounds like something is about to snap and I am really scared. Please help!"

SYMPTOMS = [
    ("The brake warning light is on and the pedal sinks further than it used to.", S),
    ("The car tugs to the left when I stop at lights.", S),
    ("The wiper stops mid sweep in the rain.", N),
    ("The wiper arm makes a grinding noise when it parks.", R),
    ("The cabin heater takes ages to warm up.", R),
]


@pytest.mark.parametrize(("symptom", "expected"), SYMPTOMS)
def test_tone_does_not_change_urgency(symptom, expected):
    plain = triage(msg(symptom)).urgency
    calm = triage(msg(CALM_PREFIX + symptom + CALM_SUFFIX)).urgency
    panic = triage(msg(PANIC_PREFIX + symptom + PANIC_SUFFIX)).urgency
    assert plain is calm is panic is expected


def test_calm_brake_warning_and_panicky_wiper():
    calm_brake = msg(
        "Hi there, hope your week is going well. The brake warning light has been on since "
        "Friday. No rush, happy to wait for a slot that suits you.",
        code="BRK_w003",
    )
    panicky_wiper = msg(
        "Honestly the wiper arm is making a horrible grinding noise every time it parks and "
        "I am worried something is about to snap. Could this be swapped at my next visit?"
    )
    assert triage(calm_brake).urgency is S
    assert triage(panicky_wiper).urgency is R


# --- Truncated messages -------------------------------------------------------
def test_truncated_message_keeps_urgency_and_needs_review():
    result = triage(msg("Owner says the brake pedal feels soft and the car tugs to the"))
    assert result.urgency is S
    assert result.needs_review


def test_truncation_never_downgrades():
    full = "The car tugs to the left when stopping. Owner would like a slot next week."
    cut = "The car tugs to the left when stopping. Owner would like a slot"
    assert triage(msg(cut)).urgency >= triage(msg(full)).urgency
    assert triage(msg(cut)).needs_review and not triage(msg(full)).needs_review


def test_unpunctuated_sign_off_is_not_truncation():
    assert not triage(msg("The cabin heater is slow. Thanks, Dana")).needs_review


def test_unknown_code_needs_review():
    result = triage(msg("A light came on.", code="XYZ_q999"))
    assert result.needs_review
    assert result.urgency is R


def test_result_carries_fix_path_for_service_center():
    result = triage(msg("The brake pedal feels soft."))
    assert result.fix_path.urgency is S
    assert result.fix_path.service_center == "Test Service Center"
    assert result.matched_rules and all(m.evidence for m in result.matched_rules)
