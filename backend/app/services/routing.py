"""Glass-box routing (Problem 2).

    score = 0.35·region + 0.25·priority skill + 0.25·(1 − load/cap) + 0.15·owns linked case

Only agents who are on shift (shift window in UTC and marked available) and under
capacity are eligible. The winner's reason is stored on the ticket and the timeline.
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import REGIONS, WORKABLE_STATUSES, Ticket, User
from .side_threads import note_transfer
from .timeline import add_event

WEIGHTS = {"region": 0.35, "skill": 0.25, "load": 0.25, "owner": 0.15}


@dataclass(frozen=True)
class AgentSnapshot:
    id: int
    name: str
    regions: tuple[str, ...]
    priority_skills: tuple[str, ...]
    capacity: int
    load: int
    shift_start_hour: int = 0
    shift_end_hour: int = 24
    available: bool = True

    def on_shift(self, now: datetime) -> bool:
        if not self.available:
            return False
        h, start, end = now.hour, self.shift_start_hour, self.shift_end_hour
        if start <= end:
            return start <= h < end
        return h >= start or h < end  # overnight shift


@dataclass
class Candidate:
    agent: AgentSnapshot
    score: float
    reason: str


@dataclass
class RouteDecision:
    agent_id: int | None
    agent_name: str | None
    score: float | None
    reason: str
    candidates: list[Candidate] = field(default_factory=list)


def score_agents(
    region: str,
    priority: str,
    linked_owner_ids: set[int],
    linked_ticket_by_owner: dict[int, int],
    agents: list[AgentSnapshot],
    now: datetime,
) -> RouteDecision:
    candidates: list[Candidate] = []
    for a in agents:
        if not a.on_shift(now) or a.capacity <= 0 or a.load >= a.capacity:
            continue
        region_hit = region in a.regions
        skill_hit = priority in a.priority_skills
        owner_hit = a.id in linked_owner_ids
        score = (
            WEIGHTS["region"] * region_hit
            + WEIGHTS["skill"] * skill_hit
            + WEIGHTS["load"] * (1 - a.load / a.capacity)
            + WEIGHTS["owner"] * owner_hit
        )
        parts = [
            f"{REGIONS.get(region, region)} region" if region_hit else "out-of-region fallback",
            f"{priority} skill" if skill_hit else f"no {priority} skill",
            f"load {a.load}/{a.capacity}",
        ]
        if owner_hit:
            parts.append(f"owns #{linked_ticket_by_owner[a.id]}")
        candidates.append(Candidate(a, round(score, 3), " · ".join(parts)))

    if not candidates:
        return RouteDecision(None, None, None, "Left in triage: no on-shift agent under capacity")

    candidates.sort(key=lambda c: (-c.score, c.agent.load, c.agent.id))
    best = candidates[0]
    return RouteDecision(best.agent.id, best.agent.name, best.score, best.reason, candidates)


def agent_snapshots(db: Session) -> list[AgentSnapshot]:
    loads = dict(
        db.execute(
            select(Ticket.assignee_id, func.count())
            .where(Ticket.assignee_id.is_not(None), Ticket.status.in_(WORKABLE_STATUSES))
            .group_by(Ticket.assignee_id)
        ).all()
    )
    agents = db.scalars(select(User).where(User.role == "agent").order_by(User.id)).all()
    return [
        AgentSnapshot(
            id=u.id,
            name=u.name,
            regions=tuple(u.regions),
            priority_skills=tuple(u.priority_skills),
            capacity=u.capacity,
            load=loads.get(u.id, 0),
            shift_start_hour=u.shift_start_hour,
            shift_end_hour=u.shift_end_hour,
            available=u.available,
        )
        for u in agents
    ]


def route_ticket(db: Session, ticket: Ticket, case_ids: set[int], actor_label: str = "OpsDesk router") -> RouteDecision:
    """Score agents for ``ticket`` and assign the best one (or leave it in triage)."""
    linked_owner: dict[int, int] = {}
    others = case_ids - {ticket.id}
    if others:
        for tid, owner in db.execute(
            select(Ticket.id, Ticket.assignee_id).where(Ticket.id.in_(others), Ticket.assignee_id.is_not(None))
        ).all():
            linked_owner.setdefault(owner, tid)

    agents = agent_snapshots(db)
    # The ticket's own current owner should not count its own ticket in its load.
    if ticket.assignee_id is not None and ticket.status in WORKABLE_STATUSES:
        agents = [
            AgentSnapshot(**{**a.__dict__, "load": max(a.load - 1, 0)}) if a.id == ticket.assignee_id else a
            for a in agents
        ]

    now = utcnow()
    previous_owner = ticket.assignee_id
    decision = score_agents(ticket.region, ticket.priority, set(linked_owner), linked_owner, agents, now)
    ticket.routing_reason = decision.reason
    ticket.routing_score = decision.score
    top = [{"agent": c.agent.name, "score": c.score, "reason": c.reason} for c in decision.candidates[:3]]
    if decision.agent_id is not None:
        ticket.assignee_id = decision.agent_id
        if ticket.status == "new":
            ticket.status = "open"
        add_event(
            db,
            ticket,
            "routed",
            f"Routed to {decision.agent_name} ({decision.score:.2f}): {decision.reason}",
            actor_label=actor_label,
            data={"candidates": top},
        )
    else:
        ticket.assignee_id = None
        add_event(db, ticket, "routing", decision.reason, actor_label=actor_label, data={"candidates": top})
    note_transfer(db, ticket, previous_owner, ticket.assignee_id, actor_label=actor_label)
    return decision
