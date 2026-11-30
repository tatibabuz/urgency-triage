"""CLI and OpenRouter second-opinion tests. All HTTP is mocked: no network."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from urgency_triage import FaultMessage, Urgency
from urgency_triage.cli import OUTPUT_COLUMNS, main, run
from urgency_triage.llm import (
    KEY_ENV,
    LLM_ERROR,
    MODEL_ENV,
    OPENROUTER_URL,
    LLMConfigError,
    OpenRouterClient,
    load_dotenv,
)

FAKE_KEY = "dummy-openrouter-key-for-tests"
FIELDS = [
    "message_id",
    "received_at",
    "channel",
    "customer_name",
    "vehicle_model",
    "model_year",
    "vin_last6",
    "odometer_km",
    "service_center",
    "vehicle_alert_code",
    "message_subject",
    "message_text",
    "hand_checked",
    "hand_checked_safety_fault",
]


def row(mid, code, text, hand="FALSE", name="Dana Test", vin="ABC123"):
    return {
        "message_id": mid,
        "received_at": "2026-11-15T18:00:00",
        "channel": "email",
        "customer_name": name,
        "vehicle_model": "Model 3",
        "model_year": "2022",
        "vin_last6": vin,
        "odometer_km": "1000",
        "service_center": "Test Service Center",
        "vehicle_alert_code": code,
        "message_subject": f"subject {mid}",
        "message_text": text,
        "hand_checked": "TRUE",
        "hand_checked_safety_fault": hand,
    }


ROWS = [
    row("M1", "NONE", "Cabin heat is slow to warm up."),  # routine
    row("M2", "BRK_w003", "Brake warning light on.", hand="FALSE"),  # safety_urgent
    row("M3", "NONE", "The wiper stops mid sweep."),  # soon
    row("M4", "NONE", "Rattle from the dash on rough roads."),  # routine
    row("M5", "NONE", "The brake pedal feels soft and the car tugs to the"),  # safety, truncated
]


def write_csv(path: Path, rows) -> Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return path


def reply(urgency: str, reason: str = "because") -> str:
    content = json.dumps({"urgency": urgency, "reason": reason})
    return json.dumps({"choices": [{"message": {"content": content}}]})


class FakeTransport:
    """Records requests; answers from a per-message script or a default."""

    def __init__(self, answers=None, default=None):
        self.answers = {k: list(v) for k, v in (answers or {}).items()}
        self.default = default or (200, reply("routine"), {})
        self.requests = []

    def __call__(self, url, headers, body):
        payload = json.loads(body)
        user = json.loads(payload["messages"][1]["content"])
        self.requests.append({"url": url, "headers": headers, "payload": payload, "user": user})
        key = user["message_subject"].removeprefix("subject ")
        script = self.answers.get(key)
        return script.pop(0) if script else self.default


def client(transport, tmp_path=None, **kw):
    return OpenRouterClient(
        api_key=FAKE_KEY,
        model="test/model",
        transport=transport,
        cache_dir=tmp_path,
        min_interval=0,
        sleep=lambda s: None,
        **kw,
    )


def msg_of(r):
    return FaultMessage(**r)


# --- config -------------------------------------------------------------------
def test_missing_key_or_model_fails_clearly(monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv(MODEL_ENV, raising=False)
    with pytest.raises(LLMConfigError, match=f"{KEY_ENV} and {MODEL_ENV}"):
        OpenRouterClient.from_env()
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    with pytest.raises(LLMConfigError, match=MODEL_ENV) as exc:
        OpenRouterClient.from_env()
    assert FAKE_KEY not in str(exc.value)


def test_cli_exits_2_without_config(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv(MODEL_ENV, raising=False)
    src = write_csv(tmp_path / "in.csv", ROWS)
    assert main([str(src), str(tmp_path / "out.csv"), "--llm", "--expected-rows", "5"]) == 2
    assert KEY_ENV in capsys.readouterr().err


def test_load_dotenv_does_not_override(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"{KEY_ENV}={FAKE_KEY}\n{MODEL_ENV}=from/file\n", encoding="utf-8")
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.setenv(MODEL_ENV, "from/env")
    load_dotenv(env)
    import os

    assert os.environ[KEY_ENV] == FAKE_KEY
    assert os.environ[MODEL_ENV] == "from/env"


def test_client_repr_hides_key():
    assert FAKE_KEY not in repr(client(FakeTransport()))


# --- request content -------------------------------------------------------------
def test_only_three_fields_are_sent():
    t = FakeTransport()
    client(t).opinion(msg_of(ROWS[0]))
    req = t.requests[0]
    assert req["url"] == OPENROUTER_URL
    assert set(req["user"]) == {"vehicle_alert_code", "message_subject", "message_text"}
    sent = json.dumps(req["payload"])
    assert "Dana Test" not in sent and "ABC123" not in sent
    assert req["payload"]["model"] == "test/model"
    assert req["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"


def test_system_prompt_has_tag_definitions_and_tone_rule():
    t = FakeTransport()
    client(t).opinion(msg_of(ROWS[0]))
    system = t.requests[0]["payload"]["messages"][0]["content"]
    for needle in ("safety_urgent", "ESP_w003 always", "soon", "routine", "Tone never changes"):
        assert needle in system


# --- validation and retries -------------------------------------------------------
def test_invalid_output_retried_once_then_error():
    bad = (200, json.dumps({"choices": [{"message": {"content": "not json"}}]}), {})
    t = FakeTransport(default=bad)
    op = client(t).opinion(msg_of(ROWS[0]))
    assert op.llm_urgency == LLM_ERROR
    assert len(t.requests) == 2


def test_invalid_then_valid_output():
    bad = (200, json.dumps({"choices": [{"message": {"content": '{"urgency": "panic"}'}}]}), {})
    t = FakeTransport(answers={"M1": [bad, (200, reply("soon"), {})]})
    op = client(t).opinion(msg_of(ROWS[0]))
    assert op.llm_urgency == "soon"
    assert len(t.requests) == 2


def test_fenced_json_is_accepted():
    fenced = "```json\n" + json.dumps({"urgency": "routine", "reason": "ok"}) + "\n```"
    body = json.dumps({"choices": [{"message": {"content": fenced}}]})
    op = client(FakeTransport(default=(200, body, {}))).opinion(msg_of(ROWS[0]))
    assert op.llm_urgency == "routine"


def test_429_backs_off_then_succeeds():
    sleeps = []
    t = FakeTransport(
        answers={"M1": [(429, "", {"Retry-After": "3"}), (429, "", {}), (200, reply("soon"), {})]}
    )
    c = client(t)
    c.sleep = sleeps.append
    assert c.opinion(msg_of(ROWS[0])).llm_urgency == "soon"
    assert sleeps == [3.0, 4.0]  # Retry-After honoured, then backoff_base * 2**1


def test_http_error_records_error_without_key():
    op = client(FakeTransport(default=(500, "boom", {}))).opinion(msg_of(ROWS[0]))
    assert op.llm_urgency == LLM_ERROR
    assert FAKE_KEY not in op.reason


def test_throttle_waits_between_calls():
    sleeps, now = [], [0.0]
    c = client(FakeTransport())
    c.min_interval = 1.0
    c.sleep = sleeps.append
    c.clock = lambda: now[0]
    c.opinion(msg_of(ROWS[0]))
    c.opinion(msg_of(ROWS[3]))
    assert sleeps == [1.0]


# --- cache ---------------------------------------------------------------------
def test_cache_by_message_id_avoids_second_call(tmp_path):
    t = FakeTransport(default=(200, reply("soon", "cached reason"), {}))
    c = client(t, tmp_path)
    assert c.opinion(msg_of(ROWS[0])).llm_urgency == "soon"
    assert client(t, tmp_path).opinion(msg_of(ROWS[0])).reason == "cached reason"
    assert len(t.requests) == 1
    files = list(tmp_path.rglob("*.json"))
    assert [f.stem for f in files] == ["M1"]
    assert FAKE_KEY not in files[0].read_text(encoding="utf-8")


def test_errors_are_not_cached(tmp_path):
    t = FakeTransport(default=(500, "", {}))
    client(t, tmp_path).opinion(msg_of(ROWS[0]))
    assert not list(tmp_path.rglob("*.json"))


# --- CLI -----------------------------------------------------------------------
def read_out(path):
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_rules_only_run_sorts_and_writes_columns(tmp_path):
    src = write_csv(tmp_path / "in.csv", ROWS)
    out = tmp_path / "out.csv"
    buf = io.StringIO()
    run(src, out, expected_rows=5, out=buf)
    rows = read_out(out)
    assert list(rows[0]) == OUTPUT_COLUMNS
    assert [r["message_id"] for r in rows] == ["M2", "M5", "M3", "M1", "M4"]
    assert [r["urgency"] for r in rows] == [
        "safety_urgent", "safety_urgent", "soon", "routine", "routine",
    ]  # fmt: skip
    assert all(r["llm_urgency"] == "" for r in rows)
    text = out.read_text(encoding="utf-8")
    assert "Dana Test" not in text and "ABC123" not in text
    summary = buf.getvalue()
    assert "Rows: 5 in, 5 out" in summary
    assert "M2" in summary.split("hand_checked_safety_fault=FALSE")[1]


def test_llm_only_raises_and_flags_review(tmp_path):
    src = write_csv(tmp_path / "in.csv", ROWS)
    out = tmp_path / "out.csv"
    t = FakeTransport(
        answers={
            "M1": [(200, reply("safety_urgent", "heat smell"), {})],  # raises routine
            "M3": [(200, reply("routine", "minor"), {})],  # tries to lower soon
        },
        default=(200, reply("routine"), {}),
    )
    buf = io.StringIO()
    result = run(src, out, use_llm=True, client=client(t), expected_rows=5, out=buf)
    by_id = {r.result.message_id: r for r in result}

    assert by_id["M1"].result.urgency is Urgency.SAFETY_URGENT
    assert by_id["M1"].result.needs_review
    assert by_id["M1"].result.fix_path.urgency is Urgency.SAFETY_URGENT
    assert by_id["M3"].result.urgency is Urgency.SOON  # never lowered
    assert by_id["M3"].llm_urgency == "routine"

    called = {r["user"]["message_subject"].removeprefix("subject ") for r in t.requests}
    # routine/soon rows plus the needs_review row M5; not the clean safety row M2.
    assert called == {"M1", "M3", "M4", "M5"}

    rows = read_out(out)
    assert [r["message_id"] for r in rows][:3] == ["M1", "M2", "M5"]  # original order kept
    assert rows[0]["needs_review"] == "TRUE" and rows[0]["llm_reason"] == "heat smell"
    assert "Raised by the LLM: 1" in buf.getvalue()
    assert FAKE_KEY not in out.read_text(encoding="utf-8") + buf.getvalue()


def test_llm_error_keeps_rules_tag(tmp_path):
    src = write_csv(tmp_path / "in.csv", ROWS)
    out = tmp_path / "out.csv"
    result = run(
        src,
        out,
        use_llm=True,
        client=client(FakeTransport(default=(500, "", {}))),
        expected_rows=5,
        out=io.StringIO(),
    )
    by_id = {r.result.message_id: r for r in result}
    assert by_id["M1"].llm_urgency == LLM_ERROR
    assert by_id["M1"].result.urgency is Urgency.ROUTINE


def test_payment_required_stops_after_first_call(tmp_path):
    src = write_csv(tmp_path / "in.csv", ROWS)
    t = FakeTransport(default=(402, '{"error": "no credits"}', {}))
    buf = io.StringIO()
    result = run(
        src, tmp_path / "out.csv", use_llm=True, client=client(t), expected_rows=5, out=buf
    )
    assert len(t.requests) == 1
    called = [r for r in result if r.llm_urgency]
    assert called and all(r.llm_urgency == LLM_ERROR for r in called)
    assert "no credits" in buf.getvalue()
    assert [r.result.urgency for r in result] == sorted(
        (r.rules_urgency for r in result), reverse=True
    )


def test_names_inside_message_text_are_redacted_from_output(tmp_path):
    rows = [
        *ROWS[:4],
        row("M5", "NONE", "Owner Tara Lindgren called about washer fluid.", name="Tara Lindgren"),
    ]
    src = write_csv(tmp_path / "in.csv", rows)
    out = tmp_path / "out.csv"
    t = FakeTransport(default=(200, reply("routine", "Tara reports washer fluid use."), {}))
    buf = io.StringIO()
    run(src, out, use_llm=True, client=client(t), expected_rows=5, out=buf)
    text = out.read_text(encoding="utf-8")
    assert "Tara" not in text and "Lindgren" not in text
    assert "[NAME]" in text
    assert "Tara" not in buf.getvalue()


def test_expected_row_count_is_enforced(tmp_path):
    src = write_csv(tmp_path / "in.csv", ROWS)
    with pytest.raises(SystemExit, match="Expected 300"):
        run(src, tmp_path / "out.csv", out=io.StringIO())


def test_real_batch_300_in_300_out(batch_rows, tmp_path):
    from conftest import csv_path

    out = tmp_path / "out.csv"
    rows = run(csv_path(), out, out=io.StringIO())
    assert len(rows) == 300 and len(read_out(out)) == 300
    ranks = [r.result.urgency.rank for r in rows]
    assert ranks == sorted(ranks, reverse=True)
