import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai import intent
from app.api.routes import (
    agents,
    alerts,
    auth,
    automations,
    briefing,
    case_history,
    groups,
    drafts,
    exports,
    inbox,
    insights,
    live,
    pilot,
    accounts,
    incidents,
    partner,
    supplier_portal,
    surveys,
    calendar,
    handover,
    playbooks,
    promises,
    arrivals,
    planb,
    tracker,
    proactive,
    suppliers,
    reference,
    reminders,
    routing,
    side_threads,
    similar,
    stats,
    templates,
    tickets,
)
from app.config import get_settings
from app.db.seed import seed_if_empty
from app.db.setup import setup_database
from app.platform.live import Listener, hub
from app import workers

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
    sweeper = asyncio.create_task(hub.sweep_forever())
    stop = asyncio.Event()
    jobs = workers.start(stop, s)
    try:
        yield
    finally:
        stop.set()
        sweeper.cancel()
        await asyncio.gather(*jobs)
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
app.include_router(reference.router)
app.include_router(agents.router)
app.include_router(stats.router)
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
app.include_router(templates.router)
app.include_router(alerts.router)
app.include_router(reminders.router)
app.include_router(similar.router)
app.include_router(case_history.router)
app.include_router(groups.router)
app.include_router(drafts.router)
app.include_router(briefing.router)
app.include_router(proactive.router)
app.include_router(suppliers.router)
app.include_router(incidents.router)
app.include_router(accounts.router)
app.include_router(partner.router)
app.include_router(supplier_portal.router)
app.include_router(surveys.router)
app.include_router(calendar.router)
app.include_router(handover.router)
app.include_router(playbooks.router)
app.include_router(promises.router)
app.include_router(arrivals.router)
app.include_router(planb.router)
app.include_router(tracker.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}
