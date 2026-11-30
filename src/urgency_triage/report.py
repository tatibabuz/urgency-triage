"""Safety check report: our tags against Hannah Lindqvist's 60 hand checks.

    python -m urgency_triage.report TAGGED.csv SCHEDULE.csv reports/safety_check.md

Missed faults (she says safety, we don't) are reported separately from extra
flags (we say safety, she doesn't), because a missed safety fault is the one
that really hurts. Rows she did not check are never counted as disagreements;
our safety tags on them go on a "second look" list instead.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from .booking import OVERFLOW_LATER_BAY, OVERFLOW_SAME_DAY_MOBILE

HAND_CHECKED_EXPECTED = 60
SAFETY = "safety_urgent"


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _true(value: str) -> bool:
    return value.strip().upper() == "TRUE"


@dataclass
class Comparison:
    hand: list[dict[str, str]]
    both: list[dict[str, str]]
    missed: list[dict[str, str]]
    extra: list[dict[str, str]]
    neither: list[dict[str, str]]
    unchecked_safety: list[dict[str, str]]
    booking_problems: list[tuple[dict[str, str], str]]
    schedule: dict[str, dict[str, str]]


def compare(
    tagged: list[dict[str, str]],
    schedule_rows: list[dict[str, str]],
    expected: int | None = HAND_CHECKED_EXPECTED,
) -> Comparison:
    hand = [r for r in tagged if _true(r.get("hand_checked", ""))]
    if expected is not None and len(hand) != expected:
        raise SystemExit(
            f"Expected {expected} hand-checked rows (hand_checked=TRUE), found {len(hand)}."
        )
    schedule = {r["message_id"]: r for r in schedule_rows}

    def ours(r):
        return r["urgency"] == SAFETY

    def hers(r):
        return _true(r.get("hand_checked_safety_fault", ""))

    problems = []
    for r in hand:
        if not hers(r):
            continue
        s = schedule.get(r["message_id"])
        if s is None or not s.get("slot_id"):
            problems.append((r, "no slot booked"))
        elif s["urgency"] != SAFETY:
            problems.append((r, f"booked as {s['urgency']}"))
        elif s.get("overflow") == "" and s.get("slot_type") != "service_center_bay":
            problems.append((r, f"same-day slot is {s.get('slot_type')}, not a bay"))
        elif s.get("overflow") not in ("", OVERFLOW_SAME_DAY_MOBILE, OVERFLOW_LATER_BAY):
            problems.append((r, f"unknown overflow {s.get('overflow')!r}"))
        elif s.get("overflow") and "do not drive" not in s.get("note", "").lower():
            problems.append((r, "overflow without same-day call / do-not-drive note"))

    return Comparison(
        hand=hand,
        both=[r for r in hand if hers(r) and ours(r)],
        missed=[r for r in hand if hers(r) and not ours(r)],
        extra=[r for r in hand if not hers(r) and ours(r)],
        neither=[r for r in hand if not hers(r) and not ours(r)],
        unchecked_safety=[r for r in tagged if not _true(r.get("hand_checked", "")) and ours(r)],
        booking_problems=problems,
        schedule=schedule,
    )


def _rules(r: dict[str, str]) -> str:
    matched = json.loads(r.get("matched_rules") or "[]")
    return ", ".join(m["rule"] for m in matched if m["urgency"] != "routine") or "-"


def _evidence(r: dict[str, str]) -> str:
    matched = json.loads(r.get("matched_rules") or "[]")
    first = next((m["evidence"] for m in matched if m["urgency"] != "routine"), "")
    return first.replace("|", "/")


def _slot(c: Comparison, mid: str) -> str:
    s = c.schedule.get(mid, {})
    if not s.get("slot_id"):
        return "unbooked"
    label = f"{s['slot_date']} {s['slot_start_time']} {s['slot_type']}"
    return f"{label} ({s['overflow']})" if s.get("overflow") else label


def render(c: Comparison) -> str:
    n = len(c.hand)
    her_safety = len(c.both) + len(c.missed)
    lines = [
        "# Safety check: our tags vs Hannah Lindqvist's hand checks",
        "",
        "Batch: overnight fault messages, 16 Nov 2026. Hand-checked set: rows with "
        "`hand_checked = TRUE`.",
        "",
        "## Summary",
        "",
        "| | Count |",
        "|---|---|",
        f"| Hand-checked messages | {n} |",
        f"| Both say safety | {len(c.both)} |",
        f"| **Missed faults** (Hannah: safety, us: not) | **{len(c.missed)}** |",
        f"| Extra flags (us: safety, Hannah: not) | {len(c.extra)} |",
        f"| Both say not safety | {len(c.neither)} |",
        f"| Her safety messages with a booking problem | {len(c.booking_problems)} |",
        "",
        f"Recall on her safety set: {len(c.both)}/{her_safety}"
        + (f" ({len(c.both) / her_safety:.0%})." if her_safety else "."),
        "",
        "## Missed faults",
        "",
    ]
    if c.missed:
        lines += ["| message_id | code | our tag | evidence |", "|---|---|---|---|"]
        lines += [
            f"| {r['message_id']} | {r['vehicle_alert_code']} | {r['urgency']} | {_evidence(r)} |"
            for r in c.missed
        ]
    else:
        lines.append("None. Every message Hannah marked as a safety fault is tagged safety_urgent.")
    lines += ["", "## Extra flags", ""]
    if c.extra:
        lines += ["| message_id | code | rules | evidence |", "|---|---|---|---|"]
        lines += [
            f"| {r['message_id']} | {r['vehicle_alert_code']} | {_rules(r)} | {_evidence(r)} |"
            for r in c.extra
        ]
    else:
        lines.append("None among her 60.")

    lines += [
        "",
        "## Booking of her safety messages",
        "",
        "Each must have a same-day bay, or the Monday overflow handling (same-day call, "
        "do-not-drive advice, then a same-day mobile visit or the earliest later bay).",
        "",
    ]
    if c.booking_problems:
        lines += ["| message_id | problem |", "|---|---|"]
        lines += [f"| {r['message_id']} | {why} |" for r, why in c.booking_problems]
    else:
        lines.append("No problems.")
    lines += ["", "| message_id | code | slot |", "|---|---|---|"]
    lines += [
        f"| {r['message_id']} | {r['vehicle_alert_code']} | {_slot(c, r['message_id'])} |"
        for r in c.both
    ]

    lines += [
        "",
        f"## Second look: safety_urgent on rows Hannah did not check ({len(c.unchecked_safety)})",
        "",
        "Not disagreements: she did not review these. Worth a second look by a person.",
        "",
        "| message_id | code | rules | slot |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {r['message_id']} | {r['vehicle_alert_code']} | {_rules(r)} | "
        f"{_slot(c, r['message_id'])} |"
        for r in c.unchecked_safety
    ]
    lines.append("")
    return "\n".join(lines)


def run(
    tagged_path: Path,
    schedule_path: Path,
    report_path: Path,
    out: TextIO = sys.stdout,
    expected: int | None = HAND_CHECKED_EXPECTED,
) -> Comparison:
    c = compare(_read(tagged_path), _read(schedule_path), expected)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render(c), encoding="utf-8")
    print(
        f"Hand-checked: {len(c.hand)} | both safety: {len(c.both)} | missed: {len(c.missed)} | "
        f"extra: {len(c.extra)} | booking problems: {len(c.booking_problems)} | "
        f"second look: {len(c.unchecked_safety)}",
        file=out,
    )
    print(f"Report written to {report_path}", file=out)
    return c


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m urgency_triage.report", description=__doc__)
    parser.add_argument("tagged", type=Path)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args(argv)
    run(args.tagged, args.schedule, args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
