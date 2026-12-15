"""Glass-box routing (Problem 2): beyond FIFO/LIFO, and every decision explains itself.

    score = w_region·region + w_skill·priority skill + w_load·(1 − load/cap) + w_owner·owns linked case

Language: a ticket not in English goes to the best-scoring eligible agent who speaks its
language (owners of the same case still come first). With no speaker on shift it goes
to the best score as usual, and machine translation (if on) bridges the gap.

Defaults: region 0.35, skill 0.25, load 0.25, owner 0.15. An ops lead can tune them
(stored in ``routing_config``, normalised to sum to 1) and preview the effect before
saving.

Same booking, same owner: if an eligible agent already owns an *active* ticket in
the same case, that agent gets the ticket whatever the scores say, so one guest's
problem is not split across people. Owners of the same booking (TBOH) come before
owners of other bookings joined to the case by a confirmed link. Scoring decides
only when no such owner is on shift and under capacity. (The owner weight still
rewards owners of closed linked tickets, whose context helps but who are not
mid-conversation with the agency.)

Eligibility comes first, so it can never be outweighed:
  * available (not marked unavailable)  - availability
  * inside their shift window (UTC)     - time-based
  * under capacity                      - load
Out-of-region agents stay eligible but score lower, so a ticket follows the sun
instead of waiting in triage when its region is off shift.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.language import name as language_name
from app.db.models import ACTIVE_STATUSES, REGIONS, WORKABLE_STATUSES, RoutingConfig, Ticket, User
from app.db.session import utcnow
from app.platform import alerts
from app.tickets.side_threads import note_transfer
from app.tickets.timeline import add_event

DEFAULT_WEIGHTS = {"region": 0.35, "skill": 0.25, "load": 0.25, "owner": 0.15}
WEIGHTS = DEFAULT_WEIGHTS  # backwards-compatible name
TERMS = ("region", "skill", "load", "owner")


def normalize_weights(raw: dict[str, float]) -> dict[str, float]:
    values = {k: float(raw.get(k, 0)) for k in TERMS}
    if any(v < 0 for v in values.values()):
        raise ValueError("Weights cannot be negative")
    total = sum(values.values())
    if total <= 0:
        raise ValueError("At least one weight must be above zero")
    out = {k: round(v / total, 3) for k, v in values.items()}
    out["region"] = round(out["region"] + (1 - sum(out.values())), 3)  # absorb rounding drift
    return out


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
    languages: tuple[str, ...] = ("en",)

    def in_shift(self, now: datetime) -> bool:
        h, start, end = now.hour, self.shift_start_hour, self.shift_end_hour
        if start <= end:
            return start <= h < end
        return h >= start or h < end  # overnight shift

    def on_shift(self, now: datetime) -> bool:
        return self.available and self.in_shift(now)

    @property
    def shift_label(self) -> str:
        return f"{self.shift_start_hour:02d}:00–{self.shift_end_hour:02d}:00 UTC"

    def exclusion(self, now: datetime) -> str | None:
        """Why this agent cannot take a ticket right now (None = eligible)."""
        if not self.available:
            return "Unavailable"
        if not self.in_shift(now):
            return f"Off shift (works {self.shift_label})"
        if self.capacity <= 0 or self.load >= self.capacity:
            return f"At capacity ({self.load}/{self.capacity})"
        return None


@dataclass
class Candidate:
    agent: AgentSnapshot
    score: float
    reason: str
    terms: dict[str, float] = field(default_factory=dict)  # raw 0..1 signal per term
    contributions: dict[str, float] = field(default_factory=dict)  # weight x signal


@dataclass
class RouteDecision:
    agent_id: int | None
    agent_name: str | None
    score: float | None
    reason: str
    candidates: list[Candidate] = field(default_factory=list)
    excluded: list[tuple[AgentSnapshot, str]] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))


def score_agents(
    region: str,
    priority: str,
    linked_owner_ids: set[int],
    linked_ticket_by_owner: dict[int, int],
    agents: list[AgentSnapshot],
    now: datetime,
    weights: dict[str, float] | None = None,
    active_owner_rank: dict[int, int] | None = None,
    language: str | None = None,
) -> RouteDecision:
    """Score eligible agents; an eligible owner of an active ticket in the case wins outright,
    then, for a ticket not in English, the best-scoring agent who speaks its language."""
    foreign = language if language and language != "en" else None
    w = weights or DEFAULT_WEIGHTS
    candidates: list[Candidate] = []
    excluded: list[tuple[AgentSnapshot, str]] = []
    for a in agents:
        why_not = a.exclusion(now)
        if why_not:
            excluded.append((a, why_not))
            continue
        region_hit = region in a.regions
        skill_hit = priority in a.priority_skills
        owner_hit = a.id in linked_owner_ids
        terms = {
            "region": float(region_hit),
            "skill": float(skill_hit),
            "load": round(1 - a.load / a.capacity, 3),
            "owner": float(owner_hit),
        }
        contributions = {k: round(w[k] * terms[k], 3) for k in TERMS}
        score = round(sum(w[k] * terms[k] for k in TERMS), 3)
        parts = [
            f"{REGIONS.get(region, region)} region" if region_hit else "out-of-region fallback",
            f"{priority} skill" if skill_hit else f"no {priority} skill",
            f"load {a.load}/{a.capacity}",
        ]
        if owner_hit:
            parts.append(f"owns #{linked_ticket_by_owner[a.id]}")
        if foreign and foreign in a.languages:
            parts.insert(0, f"speaks {language_name(foreign)}")
        candidates.append(Candidate(a, score, " · ".join(parts), terms, contributions))

    if not candidates:
        return RouteDecision(
            None, None, None, "Left in triage: no on-shift agent under capacity", [], excluded, dict(w)
        )

    candidates.sort(key=lambda c: (-c.score, c.agent.load, c.agent.id))
    rank = active_owner_rank or {}
    keepers = sorted((c for c in candidates if c.agent.id in rank), key=lambda c: rank[c.agent.id])  # stable: score order within a rank
    speakers = [c for c in candidates if foreign and foreign in c.agent.languages]
    if keepers:
        best = keepers[0]
        reason = f"Keeps the booking with its owner · {best.reason}"
    elif speakers:
        best = speakers[0]
        reason = best.reason if best is candidates[0] else f"Prefers a {language_name(foreign)} speaker · {best.reason}"
    else:
        best, reason = candidates[0], candidates[0].reason
        if foreign:
            reason = f"No {language_name(foreign)} speaker on shift; machine translation helps · {reason}"
    return RouteDecision(best.agent.id, best.agent.name, best.score, reason, candidates, excluded, dict(w))


def load_weights(db: Session) -> dict[str, float]:
    cfg = db.get(RoutingConfig, 1)
    if cfg is None:
        return dict(DEFAULT_WEIGHTS)
    return {"region": cfg.region, "skill": cfg.skill, "load": cfg.load, "owner": cfg.owner}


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
            languages=tuple(u.languages or ("en",)),
        )
        for u in agents
    ]


def _context(db: Session, ticket: Ticket, case_ids: set[int]) -> tuple[list[AgentSnapshot], dict[int, int], dict[int, int]]:
    linked_owner: dict[int, int] = {}
    active_owners: dict[int, int] = {}  # owner -> 0 if they own an active ticket on this booking, else 1
    others = case_ids - {ticket.id}
    if others:
        for tid, owner, status, tboh in db.execute(
            select(Ticket.id, Ticket.assignee_id, Ticket.status, Ticket.tboh)
            .where(Ticket.id.in_(others), Ticket.assignee_id.is_not(None))
            .order_by(Ticket.id)
        ).all():
            if owner is None:  # excluded by the query; narrows the type
                continue
            linked_owner.setdefault(owner, tid)
            if status in ACTIVE_STATUSES:
                same = 0 if ticket.tboh is not None and tboh == ticket.tboh else 1
                active_owners[owner] = min(active_owners.get(owner, 1), same)

    agents = agent_snapshots(db)
    # The ticket's own current owner should not count this ticket in their load.
    if ticket.assignee_id is not None and ticket.status in WORKABLE_STATUSES:
        agents = [
            AgentSnapshot(**{**a.__dict__, "load": max(a.load - 1, 0)}) if a.id == ticket.assignee_id else a
            for a in agents
        ]
    return agents, linked_owner, active_owners


def explain(db: Session, ticket: Ticket, case_ids: set[int], weights: dict[str, float] | None = None) -> RouteDecision:
    """Score every agent for ``ticket`` right now without changing anything."""
    agents, linked_owner, active_owners = _context(db, ticket, case_ids)
    return score_agents(
        ticket.region, ticket.priority, set(linked_owner), linked_owner, agents, utcnow(), weights or load_weights(db),
        active_owners, ticket.language,
    )


def decision_payload(decision: RouteDecision) -> dict[str, Any]:
    return {
        "weights": decision.weights,
        "winner_id": decision.agent_id,
        "reason": decision.reason,
        "candidates": [
            {
                "agent_id": c.agent.id,
                "name": c.agent.name,
                "regions": list(c.agent.regions),
                "priority_skills": list(c.agent.priority_skills),
                "load": c.agent.load,
                "capacity": c.agent.capacity,
                "shift": c.agent.shift_label,
                "terms": c.terms,
                "contributions": c.contributions,
                "score": c.score,
                "reason": c.reason,
            }
            for c in decision.candidates
        ],
        "excluded": [
            {
                "agent_id": a.id,
                "name": a.name,
                "regions": list(a.regions),
                "load": a.load,
                "capacity": a.capacity,
                "shift": a.shift_label,
                "why": why,
            }
            for a, why in decision.excluded
        ],
    }


def lock_staff(db: Session) -> None:
    """Lock every agent and Escalation Manager row until this transaction ends.

    Assigning work is "count each person's open tickets, then pick one". Without a lock,
    two tickets routed at the same moment both see "one free slot" on the same agent and
    both land there, past capacity. With it, the second routing waits (milliseconds) until
    the first commits, then counts again and sees the new load.

    Every caller locks the same rows in the same order (by id), so two routings cannot
    deadlock each other. Toggling availability on the Team page also waits, which is right:
    the decision should not use an availability that is changing underneath it.
    """
    db.execute(select(User.id).where(User.role.in_(("agent", "em"))).order_by(User.id).with_for_update())


def route_ticket(db: Session, ticket: Ticket, case_ids: set[int], actor_label: str = "OpsDesk router") -> RouteDecision:
    """Score agents for ``ticket`` and assign the best one (or leave it in triage)."""
    lock_staff(db)  # before counting loads, so the counts include any routing that just committed
    decision = explain(db, ticket, case_ids)
    previous_owner = ticket.assignee_id
    ticket.routing_reason = decision.reason
    ticket.routing_score = decision.score
    snapshot = decision_payload(decision)  # the full breakdown as it was at decision time
    if decision.agent_id is not None:
        ticket.assignee_id = decision.agent_id
        ticket.note_owner(utcnow())
        if ticket.status == "new":
            ticket.status = "open"
        add_event(
            db,
            ticket,
            "routed",
            f"Routed to {decision.agent_name} ({decision.score:.2f}): {decision.reason}",
            actor_label=actor_label,
            data=snapshot,
        )
        alerts.owner_changed(
            db, ticket, previous_owner, why=f"Routed to you: {decision.reason}", actor_id=None, actor_label=actor_label
        )
    else:
        ticket.assignee_id = None
        add_event(db, ticket, "routing", decision.reason, actor_label=actor_label, data=snapshot)
    note_transfer(db, ticket, previous_owner, ticket.assignee_id, actor_label=actor_label)
    return decision
