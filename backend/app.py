"""
FastAPI entrypoint for Clinic Continuity Agent.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
