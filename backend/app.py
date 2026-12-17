"""
FastAPI entrypoint for Clinic Continuity Agent.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.routes import router, seed_fallback_if_needed


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_fallback_if_needed()
    yield


app = FastAPI(
    title="Clinic Continuity Agent",
    description="AI clinical assistant powered by Hindsight longitudinal memory and Groq.",
    version="1.0.0",
    lifespan=lifespan,
)

# Explicit origins + regex so httpOnly cookies and Vercel/localhost frontends work cleanly
allowed_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
if os.getenv("FRONTEND_URL"):
    allowed_origins.append(os.getenv("FRONTEND_URL").rstrip("/"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=r"^https://.*\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/")
def root() -> dict[str, str]:
    return {"status": "ok", "service": "Clinic Continuity Agent", "health": "/api/health"}
