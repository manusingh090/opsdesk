import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .routers import auth, core, exports, insights, routing, side_threads, tickets
from .schema import setup_database
from .seed import seed_if_empty
from .services import intent
from .services.escalation import sla_monitor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    await asyncio.to_thread(setup_database)
    if s.seed_on_start:
        await asyncio.to_thread(seed_if_empty)
    await asyncio.to_thread(intent.warm_up)
    stop = asyncio.Event()
    monitor = asyncio.create_task(sla_monitor(stop, s.sla_sweep_seconds))
    try:
        yield
    finally:
        stop.set()
        await monitor


app = FastAPI(title="OpsDesk API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth.router)
app.include_router(core.router)
app.include_router(tickets.router)
app.include_router(side_threads.router)
app.include_router(side_threads.contacts_router)
app.include_router(insights.router)
app.include_router(exports.router)
app.include_router(routing.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}
