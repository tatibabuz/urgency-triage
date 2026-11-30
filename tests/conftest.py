"""Shared fixtures. The overnight batch CSV is loaded from URGENCY_TRIAGE_CSV.

The CSV holds customer data, so it is not committed. Point the env var at it:

    URGENCY_TRIAGE_CSV="/path/to/batch.csv" pytest

CSV-backed tests are skipped when the file is missing.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import pytest

from urgency_triage import FaultMessage, TriageResult, Urgency, triage

DEFAULT_CSV = (
    Path.home() / "OneDrive" / "Masaüstü" / ("Overnight Fault Message Batch (16 November 2026).csv")
)


def csv_path() -> Path:
    return Path(os.environ.get("URGENCY_TRIAGE_CSV", DEFAULT_CSV))


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="session")
def batch_rows() -> list[dict[str, str]]:
    path = csv_path()
    if not path.exists():
        pytest.skip(f"Batch CSV not found at {path}; set URGENCY_TRIAGE_CSV.")
    return load_rows(path)


@pytest.fixture(scope="session")
def batch(batch_rows: list[dict[str, str]]) -> dict[str, tuple[dict[str, str], TriageResult]]:
    """message_id -> (raw row, triage result)."""
    return {r["message_id"]: (r, triage(FaultMessage(**r))) for r in batch_rows}


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """Print rows where the rules disagree with hand_checked_safety_fault.

    That column is noisy and is NOT ground truth, so this is a report, never
    a test failure.
    """
    path = csv_path()
    if not path.exists():
        return
    rows = load_rows(path)
    tr = terminalreporter
    tr.section("hand_checked_safety_fault disagreements (informational)")
    disagreements = 0
    for row in rows:
        result = triage(FaultMessage(**row))
        hand = row.get("hand_checked_safety_fault", "").strip().upper() == "TRUE"
        ours = result.urgency is Urgency.SAFETY_URGENT
        if hand != ours:
            disagreements += 1
            rules = ",".join(m.rule for m in result.matched_rules if m.urgency > Urgency.ROUTINE)
            tr.write_line(
                f"{row['message_id']}  code={row['vehicle_alert_code']:<10} "
                f"hand={'TRUE ' if hand else 'FALSE'} rules={result.urgency.value:<13} "
                f"via {rules or '-'}"
            )
    tr.write_line(f"{disagreements} of {len(rows)} rows disagree with the hand-check column.")
