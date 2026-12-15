"""FastAPI app exposing POST /chat."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from google.genai import errors as genai_errors

from .agent import SupportAgent
from .config import settings
from .rag import get_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
agent: SupportAgent | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global agent
    get_store()  # build the FAISS index at startup, not on the first request
    agent = SupportAgent()
    yield


app = FastAPI(title="ShopEasy Support Agent", version="1.0.0", lifespan=lifespan)


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(..., min_length=1, max_length=4000)


class ToolCall(BaseModel):
    tool: str
    input: dict
    ok: bool
    output: dict = {}


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tools_used: list[ToolCall]
    sources: list[str]


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    try:
        result = await run_in_threadpool(agent.chat, req.session_id, req.message)
    except genai_errors.ClientError as e:  # 4xx from Gemini
        if e.code == 429:
            raise HTTPException(status_code=429, detail="The assistant is busy right now (rate limit), please retry shortly.")
        if e.code in (400, 401, 403) and "API key" in str(e):
            raise HTTPException(status_code=500, detail="LLM authentication failed: check GEMINI_API_KEY.")
        raise HTTPException(status_code=502, detail=f"LLM API error ({e.code}).")
    except genai_errors.ServerError as e:
        raise HTTPException(status_code=503, detail=f"LLM service unavailable ({e.code}).")
    return ChatResponse(session_id=result.session_id, reply=result.reply,
                        tools_used=result.tools_used, sources=result.sources)


@app.delete("/sessions/{session_id}")
async def reset_session(session_id: str) -> dict:
    agent.reset(session_id)
    return {"session_id": session_id, "reset": True}


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "model": settings.model, "today": settings.today().isoformat()}
