"""Nishinmoto AI backend and static file server."""

import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


ROOT = Path(__file__).resolve().parent
MODEL = os.getenv("NISHINMOTO_MODEL", "gemini-3.7-flash")
API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
MODEL_OUTPUT_BUDGET = 2048
logger = logging.getLogger("nishinmoto")
SYSTEM_INSTRUCTION = """
Anda ialah pembantu AI untuk projek Nishinmoto.

Jika pengguna bertanya siapa yang membuat, mencipta, membangunkan, atau memiliki
anda, jawab dengan jelas: "Saya dibuat oleh Nishinmoto."

Jawab dalam bahasa yang digunakan oleh pengguna. Pastikan jawapan ringkas,
padat, tepat, dan lengkap. Utamakan satu hingga tiga perenggan pendek atau
senarai ringkas. Jangan mengulang soalan dan jangan memberi penerangan panjang
jika tidak diperlukan. Untuk tutorial atau arahan teknikal, gunakan langkah
bernombor. Jika soalan tidak jelas, tanyakan satu soalan penjelasan yang ringkas.
"""
CREATOR_PHRASES = (
    "siapa yang buat kamu",
    "siapa yang membuat kamu",
    "siapa yang mencipta kamu",
    "siapa pencipta kamu",
    "siapa pembangun kamu",
    "siapa buat kamu",
    "who made you",
    "who created you",
    "who built you",
)

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover - dependency installation handles this.
    genai = None
    types = None

client = genai.Client(api_key=API_KEY) if API_KEY and genai else None


class ChatMessage(BaseModel):
    role: str
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)


def is_creator_question(question: str) -> bool:
    normalized = re.sub(r"[^\w\s]", " ", question.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return any(phrase in normalized for phrase in CREATOR_PHRASES)


def sse(payload: dict[str, Any]) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def delta(content: str) -> str:
    return sse({"choices": [{"delta": {"content": content}}]})


def sanitize_log_text(value: Any) -> str:
    text = str(value)
    if API_KEY:
        text = text.replace(API_KEY, "[REDACTED]")
    text = re.sub(r"(?i)https?://\S+", "[URL]", text)
    text = re.sub(
        r"(?i)(x-goog-api-key|api[_ -]?key)(?:\s*[:=]\s*)[^,\s}]+",
        r"\1=[REDACTED]",
        text,
    )
    return text[:500]


def enum_name(value: Any) -> str:
    raw_value = getattr(value, "value", value)
    return str(raw_value) if raw_value is not None else ""


def retry_seconds(error_text: str) -> int | None:
    match = re.search(r"retry\s+in\s+([0-9]+(?:\.[0-9]+)?)s", error_text, re.IGNORECASE)
    return math.ceil(float(match.group(1))) if match else None


def error_message(error: Exception | None = None, reason: str | None = None) -> str:
    if reason == "truncated":
        return "Jawapan terhenti sebelum teks tersedia. Sila cuba soalan yang lebih ringkas."
    if reason == "safety":
        return "Permintaan ini disekat atas sebab keselamatan. Sila cuba soalan lain."
    if error is None:
        return "Gemini tidak dapat membalas sekarang. Sila cuba lagi."

    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(error, "code", None)
    response = getattr(error, "response", None)
    if status is None and response is not None:
        status = getattr(response, "status_code", None)
    status_text = str(status).lower()
    error_text = str(error).lower()
    error_type = type(error).__name__.lower()
    auth_words = (
        "auth",
        "permission",
        "permission_denied",
        "forbidden",
        "unauthenticated",
        "api key",
        "invalid_api_key",
    )
    quota_words = (
        "quota",
        "rate limit",
        "rate_limit",
        "resource exhausted",
        "resource_exhausted",
        "too many requests",
        "too_many_requests",
    )
    safety_words = ("safety", "blocked", "blocklist", "prohibited", "harm")
    if status in {401, 403} or any(
        word in status_text or word in error_text or word in error_type
        for word in auth_words
    ):
        return "Akses Gemini ditolak. Sila semak kunci server."
    if status == 429 or any(
        word in status_text or word in error_text or word in error_type
        for word in quota_words
    ):
        seconds = retry_seconds(error_text)
        if seconds is not None:
            return f"Had penggunaan Gemini dicapai. Cuba lagi dalam {seconds} saat."
        return "Had penggunaan Gemini dicapai. Sila cuba lagi kemudian."
    if any(
        word in status_text or word in error_text or word in error_type
        for word in safety_words
    ):
        return "Permintaan ini disekat atas sebab keselamatan. Sila cuba soalan lain."
    return "Gemini tidak dapat membalas sekarang. Sila cuba lagi."


def error_event(
    error: Exception | None = None,
    reason: str | None = None,
) -> str:
    return sse({"error": error_message(error, reason)})


def gemini_contents(messages: list[ChatMessage]) -> list[Any]:
    return [
        types.Content(
            role="model" if message.role == "assistant" else "user",
            parts=[types.Part.from_text(text=message.content)],
        )
        for message in messages[-20:]
        if message.role in {"user", "assistant"} and message.content.strip()
    ]


def stream_reply(messages: list[ChatMessage]) -> Iterator[str]:
    latest_user = next(
        (message.content for message in reversed(messages) if message.role == "user"),
        "",
    )
    if is_creator_question(latest_user):
        yield delta("Saya dibuat oleh Nishinmoto.")
        yield sse({"done": True})
        return

    if not client:
        yield error_event(reason="unknown")
        return

    try:
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.4,
            max_output_tokens=MODEL_OUTPUT_BUDGET,
        )
        response_stream = client.models.generate_content_stream(
            model=MODEL,
            contents=gemini_contents(messages),
            config=config,
        )
        emitted = False
        finish_reason = ""
        finish_message = ""
        prompt_feedback = None
        for response in response_stream:
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                candidate = candidates[0]
                finish_reason = enum_name(getattr(candidate, "finish_reason", None))
                finish_message = sanitize_log_text(getattr(candidate, "finish_message", None))
            if getattr(response, "prompt_feedback", None) is not None:
                prompt_feedback = response.prompt_feedback
            try:
                text = response.text or ""
            except (AttributeError, ValueError):
                text = ""
            if text:
                emitted = True
                yield delta(text)
        if not emitted:
            finish_name = finish_reason.upper()
            feedback_text = sanitize_log_text(prompt_feedback).lower()
            reason = (
                "truncated"
                if finish_name == "MAX_TOKENS"
                else "safety"
                if finish_name in {
                    "SAFETY",
                    "BLOCKLIST",
                    "PROHIBITED_CONTENT",
                    "SPII",
                    "IMAGE_SAFETY",
                }
                or any(word in feedback_text for word in ("safety", "blocked", "harm"))
                else "unknown"
            )
            logger.warning(
                "Gemini empty response finish_reason=%s finish_message=%s prompt_feedback=%s",
                sanitize_log_text(finish_reason),
                finish_message,
                sanitize_log_text(prompt_feedback),
            )
            yield error_event(reason=reason)
            return
        yield sse({"done": True})
    except Exception as error:
        logger.warning(
            "Gemini stream failure type=%s message=%s",
            type(error).__name__,
            sanitize_log_text(error),
        )
        yield error_event(error)


app = FastAPI(title="Nishinmoto AI")
app.mount("/assets", StaticFiles(directory=ROOT / "assets"), name="assets")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "index.html")


@app.get("/styles.css")
def styles() -> FileResponse:
    return FileResponse(ROOT / "styles.css", media_type="text/css")


@app.get("/app.js")
def script() -> FileResponse:
    return FileResponse(ROOT / "app.js", media_type="text/javascript")


@app.get("/api/health")
def health() -> JSONResponse:
    return JSONResponse({"configured": bool(API_KEY and client), "model": MODEL})


@app.post("/api/chat")
def chat(request: ChatRequest) -> StreamingResponse:
    if not request.messages:
        raise HTTPException(status_code=400, detail="Sila hantar sekurang-kurangnya satu mesej.")
    if not client and not is_creator_question(request.messages[-1].content):
        raise HTTPException(
            status_code=503,
            detail="Gemini belum dikonfigurasi pada server. Tetapkan GEMINI_API_KEY dan mulakan semula.",
        )
    return StreamingResponse(stream_reply(request.messages[-20:]), media_type="text/event-stream")
