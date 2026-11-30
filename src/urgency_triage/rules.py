"""Deterministic urgency rules. No LLM calls, no network, no randomness.

Every rule looks at symptoms and alert codes only. None of them reads tone:
politeness, "no rush", apologies and alarmed wording ("about to snap",
"really worried") never raise or lower urgency.

The final urgency is the HIGHEST urgency across all matched rules; the default
is routine. A rule that returns routine is informational only: it can never
lower the result.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .models import FaultMessage, RuleMatch, TriageResult, Urgency, fix_path_for

# --- Alert codes --------------------------------------------------------------
NO_CODE = "NONE"
# Brake and steering families: any code with these prefixes is safety_urgent.
SAFETY_CODE_PREFIXES = ("ABS_", "BRK_", "EPAS_")
STABILITY_CODE = "ESP_w003"
COMFORT_CODES = frozenset({"HVAC_w003", "UI_a004", "CP_a004", "WIP_w001"})
KNOWN_SAFETY_CODES = frozenset(
    {"ABS_w002", "BRK_w003", "BRK_a001", "EPAS_w202", "EPAS_a191", STABILITY_CODE}
)


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# --- Text patterns ------------------------------------------------------------
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

# ESP_w003 escalates to safety_urgent on any of these.
ESP_ESCALATION = _rx(
    # Exactly the spec wording. "flashed", "stayed lit", "skidded" etc. are
    # deliberately NOT included (decided 2026-11-30); widen only with sign-off.
    r"\b(unsettled|slid|flashing|stayed\s+on)\b"
)

PEDAL = _rx(r"\bpedal\b")
SOFT_PEDAL = _rx(
    r"\b(soft\w*|spong\w*|sink\w*|sank|further|more\s+travel|floor"
    r"|right\s+down|long\s+way\s+down"
    r"|(?:goes|go|went|going|gone|feels?|felt|is|was)\s+(?:a\s+bit\s+|a\s+little\s+|quite\s+|very\s+)?long)\b"
)

# A directional pull: "tugs gently to the left", "pulls slightly to one side".
DIRECTIONAL_PULL = _rx(
    r"\b(pull\w*|tug\w*|drift\w*|jerk\w*)\b(?:\s+[\w-]+){0,3}?\s+"
    r"(?:to\s+(?:the\s+)?)?(left|right|one\s+side)\b"
)
BRAKING_CONTEXT = _rx(r"\b(stop\w*|brak\w*|slow\w*|halt|lights|junctions?)\b")

GRINDING = _rx(r"\bgrind\w*")
GRINDING_BRAKE_CONTEXT = _rx(r"\b(pedal|wheels?|brak\w*|stop\w*|stopped|lights)\b")
WIPER_CONTEXT = _rx(r"\b(wipers?|blades?|arm|parks?)\b")

STEERING_SUBJECT = _rx(r"\b(steering|steers?|wheel)\b")
STEERING_SYMPTOM = _rx(r"\b(heav\w*|stiff\w*|loose\w*|wobbl\w*|shimm\w*)\b")

WORSENING = _rx(
    r"\b(getting\s+worse|gets\s+worse|got\s+worse|growing\s+worse|worsening"
    r"|worse\s+(?:each|every)\s+\w+|worse\s+over\b|worse\s+when\b|is\s+worse\b)"
)
# Words in the few words before a worsening phrase that make it negated or
# hypothetical ("not getting worse", "before it gets worse").
WORSENING_GUARD = _rx(r"\b(not|n't|never|before|in\s+case|if|until)\b")
BRAKE_STEER_STABILITY_TOPIC = _rx(r"\b(brak\w*|pedal|steer\w*|stability|traction|abs)\b")

WIPER = _rx(r"\b(wipers?|blades?)\b")
WIPER_MID_SWEEP = _rx(r"\b(mid[-\s]?sweep|halfway|partway|middle\s+of\s+(?:its|the)\s+sweep)\b")
WIPER_STREAK = _rx(r"\b(streak\w*|smear\w*|skipping|not\s+clearing)\b")
# Rain must be happening while the wiper fails. "Since the rain started" or
# "since the storm" describes when it began, not a visibility loss in rain.
DURING_RAIN = _rx(
    r"\b(when\s+it\s+rains|in\s+the\s+rain|(?:it's|it\s+is|is)\s+raining"
    r"|rains\s+hard|every\s+time\s+it\s+rains|clearing\s+the\s+rain|rain\s+gets\s+heavy)\b"
)

ROUTINE_TOPICS = _rx(
    r"\b(wipers?|washer|charge\s+port|charg\w*|screen|touchscreen|app|phone\s+key"
    r"|heat\w*|defrost|fan|range|rattl\w*|clunk\w*|knock\w*|thump\w*|bouncy"
    r"|suspension|door|seat|tyre|camera|hum)\b"
)

TRUNCATION_MARKERS = _rx(r"\b(cut\s+off|clipped|call\s+dropped)\b")
# Unpunctuated sign-offs ("Thanks", "Thanks, Dana") are complete messages.
SIGN_OFF = _rx(r"\b(thanks|many\s+thanks|thank\s+you|cheers|regards)(?:,\s*[A-Z][\w'-]*)?\s*$")
_TERMINAL_PUNCTUATION = (".", "!", "?", '"', "'", ")", "”")


# --- Helpers ------------------------------------------------------------------
def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def _first_sentence(text: str, *patterns: re.Pattern[str]) -> str | None:
    """First sentence in which every pattern matches."""
    for sentence in sentences(text):
        if all(p.search(sentence) for p in patterns):
            return sentence
    return None


def _code(msg: FaultMessage) -> str:
    return msg.vehicle_alert_code.strip() or NO_CODE


def is_truncated(msg: FaultMessage) -> bool:
    text = msg.message_text.rstrip()
    if not text:
        return True
    if not text.endswith(_TERMINAL_PUNCTUATION) and not SIGN_OFF.search(text):
        return True
    return bool(TRUNCATION_MARKERS.search(text) or TRUNCATION_MARKERS.search(msg.message_subject))


def is_unknown_code(msg: FaultMessage) -> bool:
    code = _code(msg)
    return code.upper() != NO_CODE and code not in KNOWN_SAFETY_CODES | COMFORT_CODES


# --- Rules --------------------------------------------------------------------
@dataclass(frozen=True)
class Rule:
    name: str
    description: str
    check: Callable[[FaultMessage], RuleMatch | None]


def _match(name: str, urgency: Urgency, evidence: str) -> RuleMatch:
    return RuleMatch(rule=name, urgency=urgency, evidence=evidence)


def alert_code_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 1: brake/steering codes, ESP_w003 handling, comfort codes."""
    name = "alert_code"
    code = _code(msg)
    if code.startswith(SAFETY_CODE_PREFIXES):
        return _match(name, Urgency.SAFETY_URGENT, f"Brake/steering alert code {code}")
    if code == STABILITY_CODE:
        hit = ESP_ESCALATION.search(msg.message_text)
        if hit:
            sentence = _first_sentence(msg.message_text, ESP_ESCALATION) or hit.group(0)
            return _match(name, Urgency.SAFETY_URGENT, f"{code} + '{hit.group(0)}': {sentence}")
        return _match(
            name,
            Urgency.SOON,
            f"{code} without unsettled/slid/flashing/stayed-on wording",
        )
    if code in COMFORT_CODES:
        return _match(name, Urgency.ROUTINE, f"Comfort/convenience alert code {code}")
    return None


def soft_pedal_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 2: soft, spongy, sinking, long or floored pedal. No code needed."""
    sentence = _first_sentence(msg.message_text, PEDAL, SOFT_PEDAL)
    if sentence:
        return _match("soft_pedal", Urgency.SAFETY_URGENT, sentence)
    return None


def pull_or_grind_when_braking_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 3: pulls/tugs/drifts when stopping, or grinding at stops."""
    sentence = _first_sentence(msg.message_text, DIRECTIONAL_PULL, BRAKING_CONTEXT)
    if sentence:
        return _match("pull_or_drift_when_braking", Urgency.SAFETY_URGENT, sentence)
    for sentence in sentences(msg.message_text):
        if (
            GRINDING.search(sentence)
            and GRINDING_BRAKE_CONTEXT.search(sentence)
            and not WIPER_CONTEXT.search(sentence)
        ):
            return _match("grinding_at_stops", Urgency.SAFETY_URGENT, sentence)
    return None


def steering_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 4: steering heavy, stiff, loose, pulling, wobbling or shimmying."""
    sentence = _first_sentence(msg.message_text, STEERING_SUBJECT, STEERING_SYMPTOM)
    if sentence:
        return _match("steering_symptom", Urgency.SAFETY_URGENT, sentence)
    sentence = _first_sentence(msg.message_text, DIRECTIONAL_PULL)
    if sentence:
        return _match("steering_pull", Urgency.SAFETY_URGENT, sentence)
    return None


def worsening_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 5: 'getting worse' on a brake, steering or stability symptom."""
    text = msg.message_text
    if not BRAKE_STEER_STABILITY_TOPIC.search(text):
        return None
    for sentence in sentences(text):
        for hit in WORSENING.finditer(sentence):
            preceding = " ".join(sentence[: hit.start()].split()[-5:])
            if WORSENING_GUARD.search(preceding):
                continue
            return _match("worsening_brake_steering_stability", Urgency.SAFETY_URGENT, sentence)
    return None


def wiper_visibility_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 7: wiper stops mid-sweep, or streaks across the view in rain."""
    text = msg.message_text
    sentence = _first_sentence(text, WIPER, WIPER_MID_SWEEP)
    if sentence:
        return _match("wiper_visibility", Urgency.SOON, sentence)
    if WIPER.search(text) and DURING_RAIN.search(text):
        sentence = _first_sentence(text, WIPER_STREAK)
        if sentence:
            rain = _first_sentence(text, DURING_RAIN)
            evidence = sentence if rain == sentence else f"{sentence} / {rain}"
            return _match("wiper_visibility", Urgency.SOON, evidence)
    return None


def routine_topics_rule(msg: FaultMessage) -> RuleMatch | None:
    """Rule 6: comfort/convenience topics. Informational; never lowers urgency."""
    sentence = _first_sentence(msg.message_text, ROUTINE_TOPICS)
    if sentence:
        return _match("comfort_or_convenience", Urgency.ROUTINE, sentence)
    return None


RULES: list[Rule] = [
    Rule("alert_code", "Rule 1: alert-code families", alert_code_rule),
    Rule("soft_pedal", "Rule 2: soft/spongy/sinking pedal", soft_pedal_rule),
    Rule(
        "pull_or_grind",
        "Rule 3: pull/drift or grinding when braking",
        pull_or_grind_when_braking_rule,
    ),
    Rule("steering", "Rule 4: steering symptom", steering_rule),
    Rule("worsening", "Rule 5: worsening brake/steering/stability symptom", worsening_rule),
    Rule("comfort", "Rule 6: comfort/convenience (routine)", routine_topics_rule),
    Rule("wiper_visibility", "Rule 7: wiper visibility in rain", wiper_visibility_rule),
]


# --- Entry points -------------------------------------------------------------
def triage(msg: FaultMessage, rules: Iterable[Rule] = RULES) -> TriageResult:
    matches = [m for rule in rules if (m := rule.check(msg)) is not None]
    urgency = max((m.urgency for m in matches), default=Urgency.ROUTINE)

    reasons: list[str] = []
    if is_truncated(msg):
        reasons.append("Message text looks truncated; triaged on the text that exists.")
    if is_unknown_code(msg):
        reasons.append(f"Unknown alert code {_code(msg)!r}; no code rule applied.")

    return TriageResult(
        message_id=msg.message_id,
        urgency=urgency,
        fix_path=fix_path_for(urgency, msg.service_center),
        matched_rules=matches,
        needs_review=bool(reasons),
        review_reasons=reasons,
    )


def triage_many(msgs: Iterable[FaultMessage]) -> list[TriageResult]:
    return [triage(m) for m in msgs]
