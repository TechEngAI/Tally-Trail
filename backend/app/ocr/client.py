"""OCR clients (AI-02): two independent reads per sheet, strict JSON, cached for the demo.

Every client only transcribes. A read either carries a validated `OcrResult` or an `error`; it never
raises for provider problems (timeouts, HTTP errors, malformed output), so the worker can record the
outcome and let the job queue retry. Configuration mistakes (no model, no API key) do raise.
"""

import asyncio
import base64
import hashlib
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter, ValidationError

from app.core.config import Settings
from app.ocr.prompt import PROMPT_VERSION, SYSTEM_PROMPT, USER_PROMPT
from app.ocr.schema import FIGURE_FIELDS, OcrResult

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
# Room for a full transcription plus any reasoning the model does first.
ANTHROPIC_MAX_TOKENS = 16_000
TIMEOUT_SECONDS = 60.0
SUPPORTED_CONTENT_TYPES = frozenset({"image/jpeg", "image/png"})
# Raw model text kept on a failed parse, for diagnosis (never contains secrets: it is model output).
RAW_TEXT_LIMIT = 4_000

Provider = Literal["groq", "anthropic", "fake"]
JsonObject = dict[str, JsonValue]
_json_object = TypeAdapter(JsonObject)


class OcrConfigError(ValueError):
    """An OCR slot is misconfigured (unknown provider, no model, no API key)."""


class OcrRead(BaseModel):
    """One read of one image: the model's raw JSON, and either a validated result or an error."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str
    model: str
    prompt_version: str
    raw: JsonObject
    result: OcrResult | None
    error: str | None


class OcrClient(Protocol):
    """Anything that turns a sheet image into an `OcrRead`."""

    @property
    def provider(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def prompt_version(self) -> str: ...

    async def read(self, image: bytes, content_type: str) -> OcrRead: ...


# --- parsing (pure) ----------------------------------------------------------------------------


def _strip_code_fence(text: str) -> str:
    """Remove one surrounding Markdown code fence (```json ... ```), if present."""
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```") and stripped.count("\n") >= 1:
        body = stripped[3:-3]
        first_newline = body.find("\n")
        return body[first_newline + 1 :].strip()
    return stripped


def _describe(exc: ValidationError) -> str:
    """Field locations and messages only: never the input values."""
    parts = []
    for error in exc.errors(include_input=False, include_url=False):
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        parts.append(f"{location}: {error['msg']}")
    return "invalid read: " + "; ".join(parts)


def parse_output(text: str) -> tuple[JsonObject, OcrResult | None, str | None]:
    """Parse model text into (raw, result, error). The result is None whenever error is set."""
    candidate = _strip_code_fence(text)
    try:
        parsed: object = json.loads(candidate)
    except ValueError:
        return {"text": text[:RAW_TEXT_LIMIT]}, None, "response is not valid JSON"
    if not isinstance(parsed, dict):
        return {"text": text[:RAW_TEXT_LIMIT]}, None, "response is not a JSON object"
    raw = _json_object.validate_python(parsed)
    try:
        result = OcrResult.model_validate(parsed)
    except ValidationError as exc:
        return raw, None, _describe(exc)
    return raw, result, None


def _data_url(image: bytes, content_type: str) -> str:
    return f"data:{content_type};base64,{base64.b64encode(image).decode('ascii')}"


# --- HTTP plumbing -----------------------------------------------------------------------------


async def _post(
    http_client: httpx.AsyncClient | None,
    url: str,
    headers: Mapping[str, str],
    body: JsonObject,
) -> tuple[dict[str, object] | None, str | None]:
    """POST once (no retries). Returns (response JSON, None) or (None, error). Never raises."""
    try:
        if http_client is not None:
            response = await http_client.post(url, headers=dict(headers), json=body)
        else:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                response = await client.post(url, headers=dict(headers), json=body)
    except httpx.TimeoutException:
        return None, f"timeout after {TIMEOUT_SECONDS:.0f} s"
    except httpx.HTTPError as exc:
        return None, f"transport error: {type(exc).__name__}"
    if response.status_code != 200:
        return None, f"HTTP {response.status_code} from provider"
    try:
        payload: object = response.json()
    except ValueError:
        return None, "provider response is not JSON"
    if not isinstance(payload, dict):
        return None, "provider response is not a JSON object"
    return payload, None


_TRANSIENT_STATUS = re.compile(r"^HTTP (5\d\d|429) from provider$")


def is_transport_error(read: OcrRead) -> bool:
    """True when the read failed in transit (timeout, connection error, HTTP 5xx or 429).

    Those are worth retrying. Schema-invalid output, refusals and other HTTP errors are not.
    """
    error = read.error
    if error is None or read.result is not None:
        return False
    return (
        error.startswith("timeout after ")
        or error.startswith("transport error: ")
        or _TRANSIENT_STATUS.match(error) is not None
    )


def _unsupported(content_type: str) -> str | None:
    if content_type not in SUPPORTED_CONTENT_TYPES:
        return f"unsupported content type: {content_type}"
    return None


# --- providers ---------------------------------------------------------------------------------


class _HttpOcrClient:
    """Shared shape of the network clients."""

    provider: str = ""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not model:
            raise OcrConfigError(f"{self.provider}: a model ID is required")
        if not api_key:
            raise OcrConfigError(f"{self.provider}: an API key is required")
        self._api_key = api_key
        self.model = model
        self.prompt_version = PROMPT_VERSION
        self._http = http_client

    def __repr__(self) -> str:  # keeps the API key out of logs and tracebacks
        return f"{type(self).__name__}(model={self.model!r})"

    def _read(self, raw: JsonObject, result: OcrResult | None, error: str | None) -> OcrRead:
        return OcrRead(
            provider=self.provider,
            model=self.model,
            prompt_version=self.prompt_version,
            raw=raw,
            result=result,
            error=error,
        )

    def _from_text(self, text: str) -> OcrRead:
        return self._read(*parse_output(text))


class GroqOcrClient(_HttpOcrClient):
    """Groq's OpenAI-compatible chat completions with an image and JSON mode, temperature 0."""

    provider = "groq"

    def request_body(self, image: bytes, content_type: str) -> JsonObject:
        """The exact JSON sent to Groq (public for tests)."""
        return {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": USER_PROMPT},
                        {"type": "image_url", "image_url": {"url": _data_url(image, content_type)}},
                    ],
                },
            ],
        }

    async def read(self, image: bytes, content_type: str) -> OcrRead:
        """Transcribe one image. Provider failures come back as `OcrRead.error`."""
        if (problem := _unsupported(content_type)) is not None:
            return self._read({}, None, problem)
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload, error = await _post(
            self._http, GROQ_URL, headers, self.request_body(image, content_type)
        )
        if payload is None:
            return self._read({}, None, error)
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return self._read({}, None, "provider response has no choices")
        choice = choices[0]
        message = choice.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            return self._read({}, None, "provider response has no message content")
        if choice.get("finish_reason") == "length":
            return self._read({"text": content[:RAW_TEXT_LIMIT]}, None, "response was truncated")
        return self._from_text(content)


class AnthropicOcrClient(_HttpOcrClient):
    """Anthropic Messages API with an image block; the JSON text of the reply is parsed.

    No `temperature`: API version 2026-10-21 rejects sampling parameters on every model.
    The key goes in `Authorization: Bearer`, as the 2026-10-21 SDKs send it (the API accepts
    either that or `X-Api-Key`).
    """

    provider = "anthropic"

    def request_body(self, image: bytes, content_type: str) -> JsonObject:
        """The exact JSON sent to Anthropic (public for tests)."""
        return {
            "model": self.model,
            "max_tokens": ANTHROPIC_MAX_TOKENS,
            "system": SYSTEM_PROMPT,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": content_type,
                                "data": base64.b64encode(image).decode("ascii"),
                            },
                        },
                        {"type": "text", "text": USER_PROMPT},
                    ],
                }
            ],
        }

    async def read(self, image: bytes, content_type: str) -> OcrRead:
        """Transcribe one image. Provider failures come back as `OcrRead.error`."""
        if (problem := _unsupported(content_type)) is not None:
            return self._read({}, None, problem)
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "anthropic-version": ANTHROPIC_VERSION,
        }
        payload, error = await _post(
            self._http, ANTHROPIC_URL, headers, self.request_body(image, content_type)
        )
        if payload is None:
            return self._read({}, None, error)
        stop_reason = payload.get("stop_reason")
        if stop_reason == "refusal":
            return self._read({}, None, "the model declined to transcribe this image")
        blocks = payload.get("content")
        if not isinstance(blocks, list):
            return self._read({}, None, "provider response has no content")
        # Only text blocks carry the answer; thinking blocks (if any) are skipped.
        text = "".join(
            block["text"]
            for block in blocks
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
        if stop_reason == "max_tokens":
            return self._read({"text": text[:RAW_TEXT_LIMIT]}, None, "response was truncated")
        if not text:
            return self._read({}, None, "provider response has no text")
        return self._from_text(text)


# --- fake (tests and offline demos) ------------------------------------------------------------


def image_digest(image: bytes) -> str:
    """sha256 of the image bytes, hex."""
    return hashlib.sha256(image).hexdigest()


class FakeOcrClient:
    """Returns ground-truth values for known images, with optional injected misreads.

    `truth` maps an image's sha256 (hex) to a record in the generator's ground_truth.jsonl shape:
    {"fields": {"pu_code": ..., "registered": ..., ...}, "words": {...}}.
    `misreads` maps an image's sha256 to {field: value} overrides applied to the figures.
    An unknown image reads as illegible with every value null.
    """

    provider = "fake"

    def __init__(
        self,
        truth: Mapping[str, Mapping[str, object]] | None = None,
        *,
        misreads: Mapping[str, Mapping[str, int | None]] | None = None,
        model: str = "fake",
        prompt_version: str = PROMPT_VERSION,
    ) -> None:
        self._truth = dict(truth or {})
        self._misreads = dict(misreads or {})
        self.model = model
        self.prompt_version = prompt_version
        self.calls = 0

    @classmethod
    def from_ground_truth(
        cls,
        jsonl_path: Path,
        *,
        misreads: Mapping[str, Mapping[str, int | None]] | None = None,
        model: str = "fake",
    ) -> "FakeOcrClient":
        """Load a generator ground_truth.jsonl; images are read relative to its folder.

        `misreads` here is keyed by the JSONL `image` path (e.g. "INEC/SIM-00012.jpg").
        """
        root = jsonl_path.parent
        truth: dict[str, Mapping[str, object]] = {}
        by_digest: dict[str, Mapping[str, int | None]] = {}
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            digest = image_digest((root / record["image"]).read_bytes())
            truth[digest] = record
            if misreads and record["image"] in misreads:
                by_digest[digest] = misreads[record["image"]]
        return cls(truth, misreads=by_digest, model=model)

    async def read(self, image: bytes, content_type: str) -> OcrRead:
        """Answer from the truth table; never touches the network."""
        self.calls += 1
        digest = image_digest(image)
        record = self._truth.get(digest)
        answer: dict[str, object]
        if record is None:
            answer = {
                "legible": False,
                "pu_code": None,
                "figures": dict.fromkeys(FIGURE_FIELDS),
                "words": {},
            }
        else:
            fields = record.get("fields")
            words = record.get("words")
            fields = fields if isinstance(fields, Mapping) else {}
            words = words if isinstance(words, Mapping) else {}
            figures: dict[str, object] = {name: fields.get(name) for name in FIGURE_FIELDS}
            figures.update(self._misreads.get(digest, {}))
            answer = {
                "legible": True,
                "pu_code": fields.get("pu_code"),
                "figures": figures,
                "words": {name: words.get(name) for name in FIGURE_FIELDS},
            }
        raw = _json_object.validate_python(answer)
        try:
            result: OcrResult | None = OcrResult.model_validate(raw)
            error = None
        except ValidationError as exc:
            result, error = None, _describe(exc)
        return OcrRead(
            provider=self.provider,
            model=self.model,
            prompt_version=self.prompt_version,
            raw=raw,
            result=result,
            error=error,
        )


# --- cache -------------------------------------------------------------------------------------


class CachingOcrClient:
    """Wraps a client; a stored read for the same image, provider, model, prompt and slot is reused.

    Only successful reads (a validated result) are stored, so transient failures are retried.
    """

    def __init__(self, inner: OcrClient, cache_dir: Path, *, slot: int = 1) -> None:
        self._inner = inner
        self._dir = cache_dir
        self._slot = slot

    @property
    def provider(self) -> str:
        return self._inner.provider

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def prompt_version(self) -> str:
        return self._inner.prompt_version

    def cache_key(self, image: bytes) -> str:
        """sha256 over (image sha256, provider, model, prompt version, read slot)."""
        parts = [
            image_digest(image),
            self.provider,
            self.model,
            self.prompt_version,
            str(self._slot),
        ]
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()

    def _load(self, path: Path) -> OcrRead | None:
        try:
            return OcrRead.model_validate_json(path.read_bytes())
        except (OSError, ValidationError):
            return None  # missing or unreadable entry: a miss

    def _store(self, path: Path, read: OcrRead) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(read.model_dump_json(), encoding="utf-8")
        os.replace(temporary, path)

    async def read(self, image: bytes, content_type: str) -> OcrRead:
        """Return the cached read if present; otherwise read through and store a success."""
        path = self._dir / f"{self.cache_key(image)}.json"
        cached = await asyncio.to_thread(self._load, path)
        if cached is not None:
            return cached
        read = await self._inner.read(image, content_type)
        if read.result is not None:
            await asyncio.to_thread(self._store, path, read)
        return read


# --- settings ----------------------------------------------------------------------------------


def client_for_slot(
    settings: Settings,
    slot: Literal[1, 2],
    *,
    http_client: httpx.AsyncClient | None = None,
) -> OcrClient:
    """Build the client for read slot 1 or 2 from settings. Raises OcrConfigError if incomplete."""
    provider = settings.ocr_read1_provider if slot == 1 else settings.ocr_read2_provider
    model = settings.ocr_read1_model if slot == 1 else settings.ocr_read2_model
    client: OcrClient
    if provider == "fake":
        client = FakeOcrClient(model=model or "fake")
    elif provider == "groq":
        if model is None:
            raise OcrConfigError(f"OCR_READ{slot}_MODEL is required for provider groq")
        key = settings.groq_api_key
        if key is None:
            raise OcrConfigError("GROQ_API_KEY is required for provider groq")
        client = GroqOcrClient(api_key=key.get_secret_value(), model=model, http_client=http_client)
    elif provider == "anthropic":
        model = model or settings.anthropic_model
        if model is None:
            raise OcrConfigError(
                f"OCR_READ{slot}_MODEL or ANTHROPIC_MODEL is required for provider anthropic"
            )
        anthropic_key = settings.anthropic_api_key
        if anthropic_key is None:
            raise OcrConfigError("ANTHROPIC_API_KEY is required for provider anthropic")
        client = AnthropicOcrClient(
            api_key=anthropic_key.get_secret_value(), model=model, http_client=http_client
        )
    else:  # unreachable: Settings restricts the provider
        raise OcrConfigError(f"unknown OCR provider: {provider}")
    if settings.ocr_cache:
        return CachingOcrClient(client, settings.storage_dir / "ocr_cache", slot=slot)
    return client
