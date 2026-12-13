"""Optional bulk ticket history for the Insights, export and pilot-gate demo, via Postgres COPY.

Off by default (the demo seed stays at six tickets). Turn it on with
OPSDESK_SEED_HISTORY_TICKETS=50000 or `python -m app.db.seed --reset --history 50000`.


50,000 resolved/closed tickets over the last 180 days load in a few seconds, enough
to show insights trends and an export far beyond today's ~3K-row cap. Trends are
built in so the Insights view has something real to find:

* inventory sync spikes in the last 7 days (an emerging supplier-data problem)
* refund delays ran high over the last two weeks (peaking the week before)
* special requests fall off over the last two weeks
"""

import random
from datetime import datetime, timedelta

from ..ai.intent_data import THEMES, TRAINING_EXAMPLES
from ..tickets.sla import PRIORITY_TARGET

BASE_WEIGHTS = {
    "refund_delay": 22,
    "cancellation_request": 12,
    "amendment_request": 12,
    "booking_confirmation": 14,
    "payment_issue": 10,
    "special_request": 10,
    "inventory_sync": 14,
    "supplier_no_show": 6,
}
PRIORITIES = ("P1", "P2", "P3", "P4")
PRIORITY_WEIGHTS = (1, 3, 5, 2)
SPAN_DAYS = 180

CONTEXT = [
    "Guest details are in the voucher.",
    "Please treat as priority, the agency has a corporate client.",
    "Customer has called twice today.",
    "Attaching the supplier email for reference.",
    "Kindly update on the same thread.",
]

_COLUMNS = (
    "agency_id", "title", "description", "tboh", "region", "priority", "intent", "intent_confidence",
    "intent_source", "themes", "status", "assignee_id", "sla_due_at", "sla_basis", "created_at",
    "updated_at", "resolved_at", "first_assigned_at", "hotel_name", "supplier_name",
)

# Supplier and hotel on each history ticket (for the supplier scorecard). Drawn from a separate
# random stream, so the intents, dates and everything Insights shows are unchanged. One supplier
# and one hotel are given a real problem for the scorecard to surface: they turn up in "hotel
# can't find booking" and unconfirmed-booking tickets far more often than their share elsewhere.
WEAK_SUPPLIER = "Meridian Supply Co"
WEAK_HOTEL = "Marine Lights Hotel"
SUPPLIER_PROBLEMS = ("supplier_no_show", "booking_confirmation")
NO_TBOH_SHARE = 0.10  # agencies sometimes write in without a booking reference

# Link every repeat contact to the previous ticket on the same booking, as the
# pipeline does live (exact TBOH within an agency -> auto link).
LINK_HISTORY_SQL = """
INSERT INTO ticket_links (agency_id, a_id, b_id, kind, status, reason, created_at)
SELECT agency_id, LEAST(prev_id, id), GREATEST(prev_id, id), 'tboh', 'auto', 'Same TBOH ' || tboh, created_at
FROM (
    SELECT id, agency_id, tboh, created_at,
           lag(id) OVER (PARTITION BY agency_id, tboh ORDER BY created_at, id) AS prev_id
    FROM tickets WHERE tboh LIKE '9%'
) s
WHERE prev_id IS NOT NULL
ON CONFLICT DO NOTHING
"""


def trend_multiplier(intent: str, weeks_ago: int) -> float:
    if intent == "inventory_sync" and weeks_ago == 0:
        return 2.6
    if intent == "refund_delay" and weeks_ago < 2:
        return 1.4
    if intent == "special_request" and weeks_ago < 2:
        return 0.6
    return 1.0


def _pg_text_array(values: list[str]) -> str:
    inner = ",".join('"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"' for v in values)
    return "{" + inner + "}"


# Satisfaction for about 38% of resolved history tickets: lower when the SLA was missed,
# effort harder for refunds and supplier no-shows. Deterministic (setseed).
SURVEYS_SQL = """
SELECT setseed(0.42);
INSERT INTO surveys (ticket_id, agency_id, assignee_id, csat, effort, solved, via, created_at, answered_at)
SELECT id, agency_id, assignee_id,
       CASE WHEN met THEN (CASE WHEN r1 < 0.62 THEN 5 WHEN r1 < 0.88 THEN 4 WHEN r1 < 0.96 THEN 3 ELSE 2 END)
            ELSE (CASE WHEN r1 < 0.2 THEN 5 WHEN r1 < 0.45 THEN 4 WHEN r1 < 0.7 THEN 3 WHEN r1 < 0.88 THEN 2 ELSE 1 END) END,
       GREATEST(1, (CASE WHEN r2 < 0.5 THEN 5 WHEN r2 < 0.8 THEN 4 WHEN r2 < 0.93 THEN 3 ELSE 2 END)
                   - (NOT met)::int - (intent IN ('refund_delay', 'supplier_no_show'))::int),
       r3 > (CASE WHEN met THEN 0.04 ELSE 0.12 END),
       CASE WHEN r3 < 0.5 THEN 'portal' ELSE 'link' END,
       resolved_at,
       GREATEST(resolved_at + interval '1 minute', LEAST(resolved_at + r2 * interval '20 hours', now() - (r2 + r3) * interval '3 hours'))
FROM (
    SELECT t.id, t.agency_id, t.assignee_id, t.intent, t.resolved_at, t.resolved_at <= t.sla_due_at AS met,
           random() AS pick, random() AS r1, random() AS r2, random() AS r3
    FROM tickets t
    WHERE t.status IN ('resolved', 'closed') AND t.resolved_at IS NOT NULL AND t.sla_due_at IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM surveys s WHERE s.ticket_id = t.id)
    ORDER BY t.id
) x
WHERE pick < 0.38
"""


# Playbook steps on resolved history tickets (synthetic, like all history): tickets that met
# their SLA followed the playbook more often, so the Playbooks page has something to compare.
# Deterministic: the "dice" is a hash of the ticket id.
PLAYBOOK_STEPS_SQL = """
INSERT INTO ticket_playbook_steps (ticket_id, step_id, agency_id, done_at, done_by_label)
SELECT t.id, s.id, t.agency_id,
       t.created_at + (t.resolved_at - t.created_at) * (s.position::float / (s.position + 1)), 'history'
FROM tickets t
JOIN playbooks p ON p.intent = t.intent AND p.active
JOIN playbook_steps s ON s.playbook_id = p.id
WHERE t.status IN ('resolved', 'closed') AND t.resolved_at IS NOT NULL AND t.sla_due_at IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM ticket_playbook_steps x WHERE x.ticket_id = t.id)
  AND (
    (abs(hashtext(t.id::text)) % 1000) < (CASE WHEN t.resolved_at <= t.sla_due_at THEN 780 ELSE 350 END)
    OR (s.position <= 2 AND (abs(hashtext(t.id::text || 'p')) % 1000) < 900)
  )
"""


def generate_history(
    raw_conn,  # noqa: ANN001  psycopg Connection
    n: int,
    now: datetime,
    agencies: list[tuple[int, str]],  # (agency_id, region)
    agents_by_region: dict[str, list[int]],
    seed: int = 7,
    hotels_by_region: dict[str, list[str]] | None = None,
    suppliers: list[str] | None = None,
    tier_factor: dict[int, float] | None = None,  # agency_id -> SLA factor of its tier
) -> int:
    rng = random.Random(seed)
    who = random.Random(seed + 1)  # supplier / hotel picks only: keeps `rng`'s sequence as it was
    hotels_by_region = hotels_by_region or {}
    suppliers = suppliers or []

    def supplier_for(intent: str) -> str | None:
        if not suppliers:
            return None
        if intent in SUPPLIER_PROBLEMS and WEAK_SUPPLIER in suppliers and who.random() < 0.5:
            return WEAK_SUPPLIER
        return who.choice(suppliers)

    def hotel_for(region: str, intent: str) -> str | None:
        options = hotels_by_region.get(region) or []
        if not options:
            return None
        if intent == "supplier_no_show" and WEAK_HOTEL in options and who.random() < 0.6:
            return WEAK_HOTEL
        return who.choice(options)
    intents = list(BASE_WEIGHTS)
    weights = {w: [BASE_WEIGHTS[i] * trend_multiplier(i, w) for i in intents] for w in range(SPAN_DAYS // 7 + 2)}
    tboh_pool: dict[int, list[str]] = {aid: [] for aid, _ in agencies}

    with raw_conn.cursor() as cur, cur.copy(f"COPY tickets ({', '.join(_COLUMNS)}) FROM STDIN") as cp:
        for _ in range(n):
            age = timedelta(hours=rng.uniform(6, SPAN_DAYS * 24))
            created = now - age
            intent = rng.choices(intents, weights=weights[age.days // 7])[0]
            agency_id, region = rng.choice(agencies)

            pool = tboh_pool[agency_id]
            if rng.random() < NO_TBOH_SHARE:
                tboh = None
            elif pool and rng.random() < 0.15:  # repeat contact on the same booking
                tboh = rng.choice(pool)
            else:
                tboh = f"9{rng.randrange(10**6):06d}"
                pool.append(tboh)
                if len(pool) > 400:
                    pool.pop(0)

            priority = rng.choices(PRIORITIES, weights=PRIORITY_WEIGHTS)[0]
            target = PRIORITY_TARGET[priority] * (tier_factor or {}).get(agency_id, 1.0)
            due = created + target
            share = rng.uniform(0.1, 0.95) if rng.random() < 0.86 else rng.uniform(1.05, 3.0)
            resolved = min(created + target * share, now - timedelta(minutes=5))

            # Time to owner: most tickets auto-route in seconds; some wait in triage for a person.
            if rng.random() < 0.91:
                to_owner = timedelta(seconds=rng.expovariate(1 / 25))
            else:
                to_owner = timedelta(minutes=rng.uniform(5, 90))
            first_owner = min(created + to_owner, resolved - timedelta(seconds=30))
            first_owner = max(first_owner, created)

            low = rng.random() < 0.03
            title = rng.choice(TRAINING_EXAMPLES[intent])
            cp.write_row(
                (
                    agency_id,
                    title,
                    f"{title}. {rng.choice(CONTEXT)}",
                    tboh,
                    region,
                    priority,
                    intent,
                    round(rng.uniform(0.3, 0.44) if low else rng.uniform(0.5, 0.99), 2),
                    "auto_low" if low else "auto",
                    _pg_text_array([THEMES[intent]]),
                    rng.choice(("closed", "closed", "resolved")),
                    rng.choice(agents_by_region[region]),
                    due,
                    f"{priority} target {target.total_seconds() / 3600:g}h",
                    created,
                    resolved,
                    resolved,
                    first_owner,
                    hotel_for(region, intent),
                    supplier_for(intent),
                )
            )
    with raw_conn.cursor() as cur:
        cur.execute(LINK_HISTORY_SQL)
    return n
