# urgency-triage

**Brake warnings now come first.** A morning fault queue for a car service
team: 300 overnight customer messages are tagged by urgency, booked into this
week's service slots and shown on one page, so a calm "no rush" brake fault
no longer waits behind a loud wiper complaint.

## At a glance

| | |
|---|---|
| **Result** | All 105 brake, steering and stability faults sit in the first 105 rows (before: scattered up to #299). All 60 that a person checked by hand are caught, 0 missed. All 300 messages booked, 0 safety faults left without a slot. |
| **Example** | “Sorry to bother you… the brake pedal goes a bit long” moved from #291 to #79, ahead of an angry wiper message. |
| **Deck** | [Brakes first: the Morning fault queue (PDF, 13 slides)](docs/brakes_first_morning_fault_queue.pdf) |
| **Demo** | `streamlit run app.py`: paste any message and see where it lands ([screenshot](docs/morning_queue_msg10309.jpg)) |
| **Cost** | About 7 cents of model calls for the whole batch; 181 automated tests |
| **Stack** | Python, Pydantic, OpenRouter · Claude Haiku, Streamlit, pytest, Claude Code |

**Key decisions**

- **Tag by the symptom, never the tone.** 41 of the 105 safety faults had no
  alert code, often in polite words.
- **Rules decide, the model only checks.** Claude Haiku gives a second
  opinion but can only raise a tag, never lower it.
- **Code enforces, the model chooses.** A booking tool rejects taken, wrong
  or late slots, so a model slip costs a review, never a missed brake fault.
- **The top of the queue is the call list.** The 81 safety cases without a
  same-day bay come first, because those drivers still need a call this
  morning.

**My role.** I set the rules, the priorities and the trade-offs, directed
Claude Code to build it, reviewed its output and made the judgment calls
(some of them reversed later, see [Design decisions](#design-decisions)). The
prompts are in [How this was built](#how-this-was-built). Customer names and
the raw message batch stay out of this repo.

**Known limits.** Monday has 24 bays for 105 safety faults, so 73 wait until
Tuesday or Wednesday after a same-day call. Keyword rules can miss unusual
wording. The slot data has no service center, and 45 safety tags have not
been checked by a person yet.

---

The rules are deterministic Pydantic v2 code: the same message always gets
the same tag, and the rules themselves make no model or network calls (the
LLM second opinion and booking are optional steps, below).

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

## Sorting a batch (CLI)

```bash
python -m urgency_triage.cli INPUT.csv OUTPUT.csv          # rules only
python -m urgency_triage.cli INPUT.csv OUTPUT.csv --llm    # + OpenRouter second opinion
```

The rules tag every row. With `--llm`, rows tagged `routine` or `soon`, or
flagged `needs_review`, also go to the model named in `OPENROUTER_MODEL`
(default choice: `anthropic/claude-haiku-5.5`; `anthropic/claude-sonnet-5.5`
or `openai/gpt-6-luna` also work). Only `vehicle_alert_code`,
`message_subject` and `message_text` are sent. The model may only raise a tag;
when it does, `needs_review` is set. Invalid replies are retried once, then
recorded as `llm_urgency=error` and the rules' tag is kept. HTTP 429 is retried
with backoff; 401/402/403 stop the LLM step at the first call. Replies are
cached in `.llm_cache/` by model and message_id.

Put `OPENROUTER_API_KEY=...` and `OPENROUTER_MODEL=...` in `.env` in the repo
root. `.env`, `.llm_cache/` and all CSVs are git-ignored; the key is never
printed, logged or cached.

The output has every input row, sorted `safety_urgent`, `soon`, `routine`
(original order inside each group), with the columns message_id,
vehicle_alert_code, urgency, fix_path, matched_rules, needs_review,
llm_urgency, llm_reason, hand_checked_safety_fault. No names or VINs. The run
fails unless 300 rows go in and 300 come out (`--expected-rows` to change).
Customer names that appear inside quoted text (evidence, LLM reasons) are
written as `[NAME]`.

[`triage_llm.csv`](triage_llm.csv) is the tagged output of the 16 Nov 2026
batch from the `--llm` run (model `anthropic/claude-haiku-5.5`; it agreed with
the rules on all 199 rows it reviewed). It is the only CSV in the repo.

## Booking a slot for every message (stage 3)

```bash
python -m urgency_triage.booking triage_llm.csv data/open_service_slots_2026-11-16_to_21.csv schedule.csv --llm
python -m urgency_triage.report triage_llm.csv schedule.csv reports/safety_check.md
```

Files: [`triage_llm.csv`](triage_llm.csv) (the 300 tagged messages),
[`data/open_service_slots_2026-11-16_to_21.csv`](data/open_service_slots_2026-11-16_to_21.csv)
(320 open slots, no customer data), [`schedule.csv`](schedule.csv) (the
result) and [`reports/safety_check.md`](reports/safety_check.md).

**The tool enforces the rules, not the model.** `BookingBook.book()` rejects a
slot that is taken, a second booking for a message, the wrong slot type, a
slot later than the tag allows, or a same-day bay for a non-safety message
while any safety message is unbooked. The model (Haiku, via OpenRouter tool
calling) is called once per message with only the slots the tool allows and
must call `book_slot`. A rejection goes back to it once; if it fails again the
tool books its own first choice and flags `needs_review`. Without `--llm` the
tool's first choice is used for every message.

**Slot rules.** One message per slot. Order: safety_urgent, soon, routine;
oldest message first. safety_urgent → same day (Mon 16 Nov) in a bay.
Monday has 24 bays for 105 safety messages, so the overflow is not silently
pushed: a same-day mobile visit if one is free, else the earliest later bay,
always with a same-day call and do-not-drive advice, flagged for review.
soon → Mon–Wed (3 business days), mobile visit or bay. routine → by Sat 21
Nov, digital faults (app, screen, key, range) to remote diagnostic or a
callback, physical faults to a mobile visit or bay, Saturday last.

**Safety check.** `report.py` compares our tags with the 60 rows Hannah
Lindqvist checked (`hand_checked = TRUE`). Missed faults (she says safety, we
don't) are reported apart from extra flags. It also checks each of her safety
messages got a same-day bay or the overflow handling. Our safety tags on rows
she did not check are a "second look" list, not disagreements.

Known gap: the slots file has no service center column, so slots cannot be
matched to each car's center (Fremont, San Jose, Dublin, Sacramento).

## Morning fault queue page (stage 4)

```bash
pip install -e ".[app]"
streamlit run app.py
```

`app.py` shows all 300 overnight messages with their tag, fix path and booked
slot. It reads `triage_llm.csv`, `schedule.csv` and the slots file, and
imports `triage` and the booking tool instead of copying them
(`src/urgency_triage/queue.py` holds the page logic), so the page cannot drift
from the real queue.

**Order.** safety_urgent, then soon, then routine. Inside safety, the overflow
cases without a same-day bay come first: they still need a same-day call and
do-not-drive advice this morning. Otherwise oldest first, ties on message_id.
Tone never moves a message.

**Paste box.** A pasted message goes through the same rules, gets its tag,
matched rules, fix path and a preview slot from the slots still free, and is
inserted where its tag puts it, highlighted in blue with its position shown.
It lives in the browser session only; the real schedule never changes.

![Morning fault queue with the pasted MSG-10309 Tahoe note tagged safety urgent at #82 of 301](docs/morning_queue_msg10309.jpg)

*The pasted MSG-10309 trip note ("no rush at all", no alert code) is tagged
safety urgent at #82 of 301 because of the sinking pedal and the grinding at
stops. It joins the overflow group that gets a same-day call; the counts above
include it.*

Acceptance checks (in `tests/test_queue_app.py`, run headless with
Streamlit's AppTest): MSG-10309, a cheerful Tahoe trip note with "no rush",
lands in safety_urgent at #82 of 301 because of "pedal goes further down" and
"faint grinding when I come to a full stop". The loud wiper message MSG-10301
is soon (#113, below every safety message) and the furious touchscreen message
MSG-10305 is routine (#301, last).

The wiper rule now also counts "can barely see / can't make out" as the wiper
not clearing the glass (MSG-10301). No tag in the 300-message batch changed.

## Slide deck (stage 5)

[`docs/brakes_first_morning_fault_queue.pdf`](docs/brakes_first_morning_fault_queue.pdf):
13 slides telling the story in four parts: the main point first (brake
warnings now come first, 60/60 caught), the problem in customers' own words,
the demo (the Tahoe note landing at #82), and what changed: the before and
after of the queue order, a wiper versus brake pair, who gets the earliest
slots, 0 safety faults unbooked, how it was built, how it was checked, key
insights and what comes next.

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
   - `ESP_w003` → always `safety_urgent`, whatever the text says (see Design decisions).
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
   is stuck up, or does not clear the glass → `soon`. Streaking, chatter or
   grinding noise while the wiper still clears the glass stays `routine`.

**Tone is never read.** Politeness, "no rush", apologies and alarmed wording
("about to snap") do not appear in any pattern. `test_tone_does_not_change_urgency`
wraps the same symptom in calm and panicky text and checks the tag is identical.

**Truncated notes.** If the text has no closing punctuation (an unpunctuated
sign-off like "Thanks, Robin" is fine) or says it was cut off, the message is
triaged on the text that exists and gets `needs_review=True`. Truncation never
lowers urgency.

## Design decisions

**ESP_w003 is always `safety_urgent`.** The first version split ESP_w003 on
the message text: `safety_urgent` if the car felt unsettled, slid, or the light
was flashing or stayed on, otherwise `soon`. It was changed to always
`safety_urgent` because:

- stability control is a safety system;
- customers cannot tell a car fault from a slippery road, so their wording is
  not a reliable signal;
- a false alarm costs far less than a missed fault.

Accepted trade-off: some normal wet-road warnings are over-triaged.

**The wiper rule was narrowed.** The first version made a streak in the rain
`soon`, which contradicted the tests that keep streaking wiper messages
(MSG-10001, MSG-10166, MSG-10252) `routine`. The rule now only covers a wiper
that stops mid-sweep, is stuck up, or does not clear the glass.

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

### Queue page prompt

The queue page (`app.py`) was built from these three instructions, given to
Claude Code in this order. Together they are the prompt for the page; with
them and this repo, the same page can be rebuilt.

> **Order.** Oldest first, with one exception for safety. Inside each tag, the
> message that has waited longest comes first, the same order the booking
> tool used, so it's fair and predictable, and tone never moves anything. The
> exception: within safety_urgent, the overflow cases that didn't get a
> same-day bay go to the very top, because they still need a same-day call
> and do-not-drive advice this morning. Ties break on message_id, so the order
> is the same on every reload.
>
> **Paste box.** A pasted message shows up in the queue, exactly where its tag
> puts it, not at the bottom. The pasted message goes through the same rules,
> gets its tag, fix path and a preview slot from the 20 slots still free, and
> is inserted into the list by the same ordering: a calm message that hides a
> brake warning lands in the safety_urgent section, above every soon and
> routine message. It's highlighted as "pasted", with a card above the queue
> showing its tag, matched rules, fix path and slot. It lives only in that
> browser session, so it never changes the real schedule.
>
> **Script and files.** The script is a new `app.py` in the repo root, run
> with `streamlit run app.py`. It reads three files that are already in the
> repo: `schedule.csv` for each message's slot, `triage_llm.csv` for the tags,
> fix paths and matched rules, and
> `data/open_service_slots_2026-11-16_to_21.csv` to find the slots still free
> for pasted messages. It doesn't copy any logic: it imports `triage` from
> `src/urgency_triage/rules.py` and the booking tool from
> `src/urgency_triage/booking.py`, so a pasted message is tagged and slotted
> by the exact same code.

One difference from the wording above: the page shows the pasted message's
position (for example "#82 of 301") in the card instead of scrolling to it.

### The change I made to Claude Code's output

**ESP_w003 wording narrowed back to the spec.** Claude Code's first version
also treated close variants as escalation words: "flashed", "stayed lit",
"skidded", "sliding", "stays on", "remained on". My prompt said to ask before
changing ESP_w003 handling, so I rejected the extension and kept only the
spec's four words. Effect on the 16 Nov batch: MSG-10284 ("warning flashed up
... the car felt fine") moved from `safety_urgent` to `soon`.

I also confirmed one interpretation Claude Code proposed: a wiper that streaks
"since the storm" stays `routine`, because that says when the problem began,
not that visibility is lost while it rains.

Both decisions were later superseded in stage 2 (see Design decisions): I made
ESP_w003 always `safety_urgent`, and narrowed the wiper rule to stuck or
not-clearing wipers only.
