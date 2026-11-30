"""Sort an overnight batch by urgency.

    python -m urgency_triage.cli INPUT.csv OUTPUT.csv [--llm]

Step 1 (always): the deterministic rules tag every row.
Step 2 (--llm only): an LLM second opinion via OpenRouter for rows tagged
routine or soon, or flagged needs_review. The LLM may only raise a tag.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from .llm import LLM_ERROR, LLMConfigError, LLMFatalError, OpenRouterClient, load_dotenv
from .models import FaultMessage, TriageResult, Urgency, fix_path_for
from .rules import triage

OUTPUT_COLUMNS = [
    "message_id",
    "received_at",
    "vehicle_alert_code",
    "urgency",
    "fix_path",
    "matched_rules",
    "needs_review",
    "llm_urgency",
    "llm_reason",
    "hand_checked",
    "hand_checked_safety_fault",
]
DEFAULT_CACHE_DIR = Path(".llm_cache")
DEFAULT_EXPECTED_ROWS = 300


@dataclass
class Row:
    raw: dict[str, str]
    result: TriageResult
    rules_urgency: Urgency
    llm_urgency: str = ""
    llm_reason: str = ""

    @property
    def raised_by_llm(self) -> bool:
        return self.result.urgency > self.rules_urgency


def needs_second_opinion(result: TriageResult) -> bool:
    return result.urgency in (Urgency.ROUTINE, Urgency.SOON) or result.needs_review


def apply_opinion(row: Row, llm_urgency: str, reason: str) -> None:
    """Record the LLM opinion; raise the tag if (and only if) it is higher."""
    row.llm_urgency, row.llm_reason = llm_urgency, reason
    if llm_urgency == LLM_ERROR:
        return
    proposed = Urgency(llm_urgency)
    if proposed > row.result.urgency:
        row.result = row.result.model_copy(
            update={
                "urgency": proposed,
                "fix_path": fix_path_for(proposed, row.result.fix_path.service_center),
                "needs_review": True,
                "review_reasons": [
                    *row.result.review_reasons,
                    f"LLM raised {row.rules_urgency.value} -> {proposed.value}.",
                ],
            }
        )


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def sort_rows(rows: list[Row]) -> list[Row]:
    # sorted() is stable, so original order is kept inside each group.
    return sorted(rows, key=lambda r: -r.result.urgency.rank)


NAME_PLACEHOLDER = "[NAME]"
_NAME_COLUMN = "customer_name"


def name_redactor(raw_rows: list[dict[str, str]]):
    """Return a function that replaces any customer name in the batch with [NAME].

    Evidence sentences and LLM reasons quote the message text, and some
    messages name the customer ("Owner Pat Example called ..."). The output
    must not contain names, so every full name and every name part of 3+
    letters from the batch is masked.
    """
    parts: set[str] = set()
    for raw in raw_rows:
        name = raw.get(_NAME_COLUMN, "").strip()
        if name:
            parts.add(name)
            parts.update(p for p in re.split(r"\s+", name) if len(p) >= 3)
    if not parts:
        return lambda text: text
    pattern = re.compile(
        r"\b(?:" + "|".join(re.escape(p) for p in sorted(parts, key=len, reverse=True)) + r")\b"
    )
    return lambda text: pattern.sub(NAME_PLACEHOLDER, text)


def write_rows(path: Path, rows: list[Row], redact=lambda text: text) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        for row in rows:
            res = row.result
            matched = [
                {**m.model_dump(mode="json"), "evidence": redact(m.evidence)}
                for m in res.matched_rules
            ]
            writer.writerow(
                {
                    "message_id": res.message_id,
                    "received_at": row.raw.get("received_at", ""),
                    "vehicle_alert_code": row.raw.get("vehicle_alert_code", ""),
                    "urgency": res.urgency.value,
                    "fix_path": res.fix_path.model_dump_json(),
                    "matched_rules": json.dumps(matched),
                    "needs_review": str(res.needs_review).upper(),
                    "llm_urgency": row.llm_urgency,
                    "llm_reason": redact(row.llm_reason),
                    "hand_checked": row.raw.get("hand_checked", ""),
                    "hand_checked_safety_fault": row.raw.get("hand_checked_safety_fault", ""),
                }
            )


def run(
    input_path: Path,
    output_path: Path,
    *,
    use_llm: bool = False,
    client: OpenRouterClient | None = None,
    expected_rows: int | None = DEFAULT_EXPECTED_ROWS,
    out: TextIO = sys.stdout,
) -> list[Row]:
    raw_rows = read_rows(input_path)
    if expected_rows is not None and len(raw_rows) != expected_rows:
        raise SystemExit(f"Expected {expected_rows} input rows, found {len(raw_rows)}.")

    rows = []
    for raw in raw_rows:
        result = triage(FaultMessage(**raw))
        rows.append(Row(raw=raw, result=result, rules_urgency=result.urgency))

    if use_llm:
        if client is None:
            client = OpenRouterClient.from_env(cache_dir=DEFAULT_CACHE_DIR)
        todo = [r for r in rows if needs_second_opinion(r.result)]
        print(f"LLM second opinion: {len(todo)} rows, model {client.model}", file=out)
        for i, row in enumerate(todo, 1):
            try:
                opinion = client.opinion(FaultMessage(**row.raw))
            except LLMFatalError as exc:
                print(f"  stopped at {i}/{len(todo)}: {exc}; rules' tags kept", file=out)
                for rest in todo[i - 1 :]:
                    apply_opinion(rest, LLM_ERROR, f"not called: {exc}")
                break
            apply_opinion(row, opinion.llm_urgency, opinion.reason)
            if i % 25 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)}", file=out)

    ordered = sort_rows(rows)
    ids = [r.result.message_id for r in ordered]
    assert len(ordered) == len(raw_rows), "row count changed"
    assert len(set(ids)) == len(ids), "duplicate message_id in output"
    redact = name_redactor(raw_rows)
    write_rows(output_path, ordered, redact)
    written = len(read_rows(output_path))
    assert written == len(raw_rows), f"wrote {written} rows, expected {len(raw_rows)}"

    print_summary(ordered, len(raw_rows), written, use_llm, out, redact)
    return ordered


def print_summary(
    rows: list[Row],
    n_in: int,
    n_out: int,
    use_llm: bool,
    out: TextIO,
    redact=lambda text: text,
) -> None:
    p = lambda *a: print(*a, file=out)  # noqa: E731
    p(f"\nRows: {n_in} in, {n_out} out")
    counts = Counter(r.result.urgency for r in rows)
    p("Count per tag:")
    for urgency in sorted(Urgency, reverse=True):
        p(f"  {urgency.value:<14} {counts[urgency]}")

    hand_false = [
        r
        for r in rows
        if r.result.urgency is Urgency.SAFETY_URGENT
        and r.raw.get("hand_checked_safety_fault", "").strip().upper() == "FALSE"
    ]
    p(f"\nsafety_urgent but hand_checked_safety_fault=FALSE: {len(hand_false)}")
    for r in hand_false:
        p(
            f"  {r.result.message_id}  {r.raw.get('vehicle_alert_code', ''):<10} "
            f"{redact(r.raw.get('message_subject', ''))}"
        )

    if use_llm:
        raised = [r for r in rows if r.raised_by_llm]
        errors = [r for r in rows if r.llm_urgency == LLM_ERROR]
        p(f"\nRaised by the LLM: {len(raised)}")
        for r in raised:
            p(
                f"  {r.result.message_id}  {r.rules_urgency.value} -> {r.result.urgency.value}: "
                f"{redact(r.llm_reason)}"
            )
        p(f"LLM errors (rules' tag kept): {len(errors)}")
        for r in errors:
            p(f"  {r.result.message_id}  {redact(r.llm_reason)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m urgency_triage.cli", description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--llm", action="store_true", help="add an OpenRouter second opinion")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument(
        "--expected-rows",
        type=int,
        default=DEFAULT_EXPECTED_ROWS,
        help="fail unless the input has exactly this many rows (0 to skip)",
    )
    args = parser.parse_args(argv)

    client = None
    if args.llm:
        load_dotenv()
        try:
            client = OpenRouterClient.from_env(cache_dir=args.cache_dir)
        except LLMConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    run(
        args.input,
        args.output,
        use_llm=args.llm,
        client=client,
        expected_rows=args.expected_rows or None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
