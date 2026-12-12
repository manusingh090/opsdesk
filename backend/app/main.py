import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .routers import auth, automations, core, exports, inbox, insights, live, pilot, routing, side_threads, tickets
from .schema import setup_database
from .seed import seed_if_empty
from .services import intent
from .services.escalation import sla_monitor
from .services.imap_poller import imap_poller
from .services.live import Listener
from .services.reading_monitor import reading_monitor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    await asyncio.to_thread(setup_database)
    if s.seed_on_start:
        await asyncio.to_thread(seed_if_empty)
    await asyncio.to_thread(intent.warm_up)
    listener = Listener()
    listener.start(asyncio.get_running_loop())
    stop = asyncio.Event()
    monitor = asyncio.create_task(sla_monitor(stop, s.sla_sweep_seconds))
    reader = asyncio.create_task(reading_monitor(stop))  # emails and tickets left half-read by a crash
    mailbox = asyncio.create_task(imap_poller(stop, s)) if s.imap_enabled else None
    if s.imap_host and not s.imap_enabled:
        logging.getLogger(__name__).warning("OPSDESK_IMAP_HOST is set but user or password is missing; IMAP poller is off")
    try:
        yield
    finally:
        stop.set()
        await monitor
        await reader
        if mailbox is not None:
            await mailbox
        await asyncio.to_thread(listener.stop)


app = FastAPI(title="OpsDesk API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)
app.include_router(auth.router)
app.include_router(core.router)
app.include_router(tickets.router)
app.include_router(side_threads.router)
app.include_router(side_threads.contacts_router)
app.include_router(insights.router)
app.include_router(exports.router)
app.include_router(routing.router)
app.include_router(live.router)
app.include_router(pilot.router)
app.include_router(automations.router)
app.include_router(inbox.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}
