from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .routers import agent, pan115

app = FastAPI(
    title="115 Save Agent API",
    version="0.1.0",
    description="Stateless FastAPI proxy & agent backend for saving resources to 115 cloud drive.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "X-115-Cookie",
        "X-LLM-Base-Url",
        "X-LLM-Api-Key",
        "X-LLM-Model",
        "X-TMDB-Base-Url",
        "X-TMDB-Api-Key",
        "X-TMDB-Proxy",
    ],
)

app.include_router(pan115.router)
app.include_router(agent.router)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
