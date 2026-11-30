# urgency-triage

Deterministic urgency rules for vehicle fault messages, as a Pydantic v2 model.
No LLM calls, no network, no randomness: the same message always gets the same tag.

```python
from urgency_triage import FaultMessage, triage

result = triage(
    FaultMessage(
        message_id="MSG-1",
        channel="email",
        vehicle_alert_code="NONE",
        message_subject="pedal",
        message_text="The brake pedal feels soft.",
        service_center="Fremont Service Center",
    )
)
result.urgency  # Urgency.SAFETY_URGENT
result.fix_path  # what the service center does next
result.matched_rules  # [RuleMatch(rule="soft_pedal", urgency=..., evidence="The brake pedal feels soft.")]
result.needs_review  # True if the text looks cut off or the alert code is unknown
```

## Setup

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # Windows; use .venv/bin/python elsewhere
URGENCY_TRIAGE_CSV="/path/to/batch.csv" .venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format --check .
```

The batch CSV holds customer data and is not committed (`*.csv` is git-ignored).
CSV-backed tests are skipped when `URGENCY_TRIAGE_CSV` does not point at a file.
After the test run, pytest prints every row where the rules disagree with the
`hand_checked_safety_fault` column. That column is noisy, so this is a report,
never a failure.

## The three fix paths

Urgencies are ordered: `routine < soon < safety_urgent`.

| Tag | Contact | Driving | Booking | Escalate if |
|---|---|---|---|---|
| `safety_urgent` | Same day | Do not drive until inspected | Tow, or earliest slot at the car's service center | – (already highest) |
| `soon` | Contact to book | Drive normally; call back if the symptom worsens or a warning appears | Listed service center within **3 business days** | Worsens → `safety_urgent`; new warning → `safety_urgent` |
| `routine` | No urgent contact | Drive normally | Listed service center, next convenient slot within **30 days**, normal work order | Worsens → `soon`; involves braking or steering → `safety_urgent` |

The thresholds live in `models.py` as `SOON_BOOKING_BUSINESS_DAYS` and
`ROUTINE_BOOKING_CALENDAR_DAYS`. `test_thresholds_are_unchanged` pins them so a
change is always deliberate. **Do not change them, or the ESP_w003 handling,
without sign-off from the triage owner.**

## Rules (in order)

Every rule returns at most one `RuleMatch(rule, urgency, evidence)`. The final
urgency is the **highest** across all matches; the default is `routine`. A
rule returning `routine` is informational and can never lower the result.

1. **Alert code** (`alert_code`)
   - Any `ABS_*`, `BRK_*`, `EPAS_*` code → `safety_urgent`.
   - `ESP_w003` → `safety_urgent` if the text says the car felt unsettled, slid
     ("slid"), or the light is "flashing" or "stayed on"; otherwise `soon`. Only these
     exact words count: "flashed", "stayed lit", "skidded" and similar do not.
   - `HVAC_w003`, `UI_a004`, `CP_a004`, `WIP_w001` → `routine` (other rules can still raise it).
   - Any other non-`NONE` code → no code match, `needs_review=True`.
2. **Soft pedal** (`soft_pedal`): a sentence with "pedal" and soft / spongy /
   sinks / goes long / to the floor / further / more travel → `safety_urgent`,
   even with no alert code.
3. **Pull or grind when braking** (`pull_or_drift_when_braking`, `grinding_at_stops`):
   a directional pull/tug/drift (to the left, right, one side) in a sentence about
   stopping or braking; or grinding with pedal/wheels/stops/lights (not wiper) → `safety_urgent`.
4. **Steering** (`steering_symptom`, `steering_pull`): steering/wheel heavy, stiff,
   loose, wobbling or shimmying, or the car pulling to one side → `safety_urgent`.
5. **Worsening** (`worsening_brake_steering_stability`): "getting worse",
   "worse each week" etc. in a message about brakes, steering or stability →
   `safety_urgent`. Negated or hypothetical wording ("not getting worse",
   "before it gets worse") does not count.
6. **Comfort and convenience** (`comfort_or_convenience`): wipers, charge port,
   screen/app, cabin heat, range, rattles, suspension clunks → `routine`.
7. **Wiper visibility** (`wiper_visibility`): a wiper that stops mid-sweep / halfway,
   or that streaks while it is raining ("when it rains", "in the rain") → `soon`.
   "Since the storm" or "since the rain started" only says when it began, so on
   its own it stays `routine`.

**Tone is never read.** Politeness, "no rush", apologies and alarmed wording
("about to snap") do not appear in any pattern. `test_tone_does_not_change_urgency`
wraps the same symptom in calm and panicky text and checks the tag is identical.

**Truncated notes.** If the text has no closing punctuation (an unpunctuated
sign-off like "Thanks, Dana" is fine) or says it was cut off, the message is
triaged on the text that exists and gets `needs_review=True`. Truncation never
lowers urgency.

## Adding a rule

1. In `rules.py`, write a function `def my_rule(msg: FaultMessage) -> RuleMatch | None`.
   Return `_match("my_rule", Urgency.X, evidence_sentence)` or `None`. Match
   symptoms only, never tone words. Use `_first_sentence(text, *patterns)` so the
   evidence is the sentence that fired.
2. Add `Rule("my_rule", "Rule N: ...", my_rule)` to `RULES`. Order only affects
   the order of `matched_rules`; the result is always the maximum.
3. Add synthetic cases to `tests/test_rules.py` (positive and negative), run the
   CSV suite, and read the disagreement summary for unexpected changes.
4. Document the rule in this README.

## How this was built

The code was written by Claude Code from a single specification prompt. I
reviewed the output and made the decisions it flagged.

### Key prompt

> Create a new Python repo, `urgency-triage`, that encodes our fault-message
> urgency rules as a Pydantic v2 model. Deterministic rules only, no LLM calls.
> [...] The final urgency is the HIGHEST across all matched rules. Default is
> routine. [...] Never use politeness, "no rush", apologies or alarmed wording
> to raise or lower urgency. [...] Do not use that column [hand_checked_safety_fault]
> as ground truth. Report any row where my rules disagree with it in a printed
> summary, not as a test failure. [...] Ask me before changing any threshold
> (3 business days, 30 days) or the ESP_w003 handling.

The full prompt also listed the models, the seven rules, the truncated-message
handling and the CSV rows to assert on. All of that is described in the
sections above.

### The change I made to Claude Code's output

**ESP_w003 wording narrowed back to the spec.** Claude Code's first version
also treated close variants as escalation words: "flashed", "stayed lit",
"skidded", "sliding", "stays on", "remained on". My prompt said to ask before
changing ESP_w003 handling, so I rejected the extension. The rule now escalates
only on the spec's four words: "unsettled", "slid", "flashing", "stayed on".
Effect on the 16 Nov batch: MSG-10284 ("warning flashed up ... the car felt
fine") moved from `safety_urgent` to `soon`. Tests in `test_esp_w003_handling`
pin this.

I also confirmed one interpretation Claude Code proposed. Rule 7 (wiper
streaks in rain → `soon`) conflicted with my own test that the panicky wiper
messages MSG-10166 and MSG-10252 stay `routine`. Both say "since the storm".
The agreed reading: "since the storm/rain" says when the problem began, not
that visibility is lost while it rains, so it stays `routine`.
`test_wiper_streak_onset_wording_is_routine` pins this.
