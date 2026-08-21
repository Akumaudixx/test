"""Nishinmoto AI backend and static file server."""

import json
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


def error_event(error: Exception | None = None) -> str:
    if error is not None:
        status = getattr(error, "status_code", None)
        if status is None:
            status = getattr(error, "code", None)
        response = getattr(error, "response", None)
        if status is None and response is not None:
            status = getattr(response, "status_code", None)
        status_text = str(status).lower()
        error_text = str(error).lower()
        error_type = type(error).__name__.lower()
        auth_words = ("auth", "permission", "forbidden", "unauthenticated", "api key")
        quota_words = ("quota", "rate limit", "resource exhausted", "too many requests")
        if status in {401, 403} or any(
            word in status_text or word in error_text or word in error_type
            for word in auth_words
        ):
            message = "Kebenaran Gemini ditolak. Sila semak GEMINI_API_KEY."
        elif status == 429 or any(
            word in status_text or word in error_text or word in error_type
            for word in quota_words
        ):
            message = "Had penggunaan Gemini telah dicapai. Sila cuba lagi kemudian."
        else:
            message = "Gemini tidak dapat membalas sekarang. Sila semak konfigurasi server dan cuba lagi."
    else:
        message = "Gemini tidak dapat membalas sekarang. Sila semak konfigurasi server dan cuba lagi."
    return sse({"error": message})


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
        yield error_event()
        return

    try:
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.4,
            max_output_tokens=600,
        )
        response_stream = client.models.generate_content_stream(
            model=MODEL,
            contents=gemini_contents(messages),
            config=config,
        )
        emitted = False
        for response in response_stream:
            text = getattr(response, "text", None)
            if text:
                emitted = True
                yield delta(text)
        if not emitted:
            yield error_event()
            return
        yield sse({"done": True})
    except Exception as error:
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
