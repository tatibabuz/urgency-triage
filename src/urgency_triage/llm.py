"""Optional second opinion from an LLM via OpenRouter.

The model may only RAISE a tag, never lower it. Only three fields of a
message are sent: vehicle_alert_code, message_subject, message_text.

The API key is read from the environment and is never printed, logged,
cached or written to any file by this module.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ValidationError

from .models import FaultMessage, Urgency

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
KEY_ENV = "OPENROUTER_API_KEY"
MODEL_ENV = "OPENROUTER_MODEL"
LLM_ERROR = "error"

SYSTEM_PROMPT = """\
You triage vehicle fault messages for a service center. Return exactly one tag.

Tags:
- safety_urgent: any ABS, BRK or EPAS alert code; ESP_w003 always; or text
  describing a soft, sinking or long brake pedal, grinding at stops, a pull or
  drift when braking, or heavy, stiff, loose or shimmying steering.
- soon: a wiper that stops mid-sweep, is stuck, or does not clear the glass.
- routine: everything else (wiper noise or streaks while it still clears,
  charge port, screen and app, cabin heat, range, rattles, suspension clunks).

Tone never changes a tag. Calm wording, "no rush", apologies, alarmed wording,
or a symptom that went away by itself do not raise or lower it. If the message
is cut off, judge the text that exists and never lower the tag because text is
missing.

Reply with JSON only, no other text:
{"urgency": "safety_urgent" | "soon" | "routine", "reason": "<one short sentence>"}
"""


class LLMConfigError(RuntimeError):
    """Missing key or model. The message never contains the key itself."""


class LLMFatalError(RuntimeError):
    """The account or key cannot make calls at all; stop instead of retrying."""


# Statuses that will fail for every message, so the run stops at the first one.
FATAL_STATUSES = {
    401: "invalid or revoked API key",
    402: "no credits on the OpenRouter account",
    403: "key not allowed to use this model",
}


class LLMVerdict(BaseModel):
    urgency: Urgency
    reason: str


@dataclass(frozen=True)
class LLMOpinion:
    """llm_urgency is an Urgency value, or "error"."""

    llm_urgency: str
    reason: str


# transport(url, headers, body) -> (status, response_text, response_headers)
Transport = Callable[[str, dict[str, str], bytes], tuple[int, str, dict[str, str]]]


def load_dotenv(path: Path = Path(".env")) -> None:
    """Load KEY=VALUE lines into os.environ without overriding existing values."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def urllib_transport(
    url: str, headers: dict[str, str], body: bytes
) -> tuple[int, str, dict[str, str]]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode("utf-8"), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})


def llm_payload(msg: FaultMessage) -> dict[str, str]:
    """The ONLY message fields that leave the machine."""
    return {
        "vehicle_alert_code": msg.vehicle_alert_code,
        "message_subject": msg.message_subject,
        "message_text": msg.message_text,
    }


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_verdict(content: str) -> LLMVerdict:
    text = _FENCE.sub("", content.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return LLMVerdict.model_validate_json(text[start : end + 1])


@dataclass
class OpenRouterClient:
    api_key: str = field(repr=False)
    model: str
    cache_dir: Path | None = None
    transport: Transport = urllib_transport
    min_interval: float = 0.5
    max_429_retries: int = 5
    backoff_base: float = 2.0
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    calls: int = 0
    _last_call: float | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, **kwargs) -> OpenRouterClient:
        key = os.environ.get(KEY_ENV, "").strip()
        model = os.environ.get(MODEL_ENV, "").strip()
        missing = [name for name, value in ((KEY_ENV, key), (MODEL_ENV, model)) if not value]
        if missing:
            raise LLMConfigError(
                f"Missing {' and '.join(missing)}. Set it in .env in the repo root "
                "or in the environment."
            )
        return cls(api_key=key, model=model, **kwargs)

    # --- cache ---------------------------------------------------------------
    def _cache_file(self, message_id: str) -> Path | None:
        if self.cache_dir is None:
            return None
        safe_model = re.sub(r"[^\w.-]+", "_", self.model)
        safe_id = re.sub(r"[^\w.-]+", "_", message_id)
        return self.cache_dir / safe_model / f"{safe_id}.json"

    def _read_cache(self, message_id: str) -> LLMOpinion | None:
        path = self._cache_file(message_id)
        if path is None or not path.is_file():
            return None
        try:
            verdict = LLMVerdict.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValidationError, ValueError):
            return None
        return LLMOpinion(verdict.urgency.value, verdict.reason)

    def _write_cache(self, message_id: str, verdict: LLMVerdict) -> None:
        path = self._cache_file(message_id)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(verdict.model_dump_json(), encoding="utf-8")

    # --- HTTP ----------------------------------------------------------------
    def _throttle(self) -> None:
        if self._last_call is not None:
            wait = self.min_interval - (self.clock() - self._last_call)
            if wait > 0:
                self.sleep(wait)
        self._last_call = self.clock()

    def _post(self, msg: FaultMessage) -> str:
        """Return the model's reply text. Raises RuntimeError on HTTP failure."""
        message = self.chat(
            {
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(llm_payload(msg))},
                ],
            }
        )
        return message.get("content") or ""

    def chat(self, request: dict) -> dict:
        """POST a chat completion and return choices[0].message.

        Handles throttling, 429 backoff and fatal statuses. `request` must not
        contain the model; it is added here.
        """
        body = json.dumps({"model": self.model, **request}).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": "urgency-triage",
        }
        for attempt in range(self.max_429_retries + 1):
            self._throttle()
            self.calls += 1
            status, text, resp_headers = self.transport(OPENROUTER_URL, headers, body)
            if status == 429 and attempt < self.max_429_retries:
                retry_after = _retry_after(resp_headers)
                self.sleep(
                    retry_after if retry_after is not None else self.backoff_base * 2**attempt
                )
                continue
            if status in FATAL_STATUSES:
                raise LLMFatalError(f"HTTP {status} ({FATAL_STATUSES[status]})")
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            try:
                message = json.loads(text)["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise TypeError("message is not an object")
                return message
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise RuntimeError("unexpected response shape") from exc
        raise RuntimeError("HTTP 429 after retries")

    def opinion(self, msg: FaultMessage) -> LLMOpinion:
        cached = self._read_cache(msg.message_id)
        if cached is not None:
            return cached
        last_error = "invalid output"
        for _ in range(2):  # first try + one retry on invalid output
            try:
                verdict = parse_verdict(self._post(msg))
            except LLMFatalError:
                raise
            except RuntimeError as exc:
                return LLMOpinion(LLM_ERROR, str(exc))
            except (ValueError, ValidationError):
                last_error = "invalid output after one retry"
                continue
            self._write_cache(msg.message_id, verdict)
            return LLMOpinion(verdict.urgency.value, verdict.reason)
        return LLMOpinion(LLM_ERROR, last_error)


def _retry_after(headers: dict[str, str]) -> float | None:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                return max(0.0, float(value))
            except ValueError:
                return None
    return None
