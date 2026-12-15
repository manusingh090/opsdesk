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
# Topics the 8 intents do not cover, written into part of the low-confidence history tickets so
# Insights has emerging themes to find. Visa letters are a new problem: only in the last week.
NOVEL_TOPICS: dict[str, list[str]] = {
    "rooming": ["Rooming list for our group not received by the hotel", "Please send the rooming list to the hotel",
                "Hotel says the group rooming list has wrong names", "Updated rooming list for the group attached"],
    "loyalty": ["Hotel loyalty points not credited for the stay", "Guest wants loyalty points added to this booking",
                "Loyalty number missing from the hotel reservation", "Please ask the hotel to add the guest's loyalty points"],
    "visa": ["Hotel visa invitation letter needed for the embassy", "Need a visa support letter from the hotel",
             "Embassy wants a hotel visa letter with the booking dates", "Visa letter from the hotel for the guest please"],
}
NOVEL_SHARE = 0.6  # of low-confidence tickets


def novel_title(i: int, days_old: int) -> str | None:
    """A topic outside the taxonomy for low-confidence ticket ``i``, or None. Its own random source,
    so the main stream (and every other demo number) is unchanged."""
    r = random.Random(i * 7919 + 13)
    if r.random() >= NOVEL_SHARE:
        return None
    topics = ["rooming", "loyalty"] + (["visa"] * 6 if days_old < 7 else [])
    return r.choice(NOVEL_TOPICS[r.choice(topics)])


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
WEAK_HOTEL_EXTRA_MISS = 0.10
SUPPLIER_PROBLEMS = ("supplier_no_show", "booking_confirmation")
NO_TBOH_SHARE = 0.10  # agencies sometimes write in without a booking reference


# Each agency has its own character (by region: one agency per region in the demo), so the
# accounts do not all look alike in Insights, agency health and the cost of misses.
#   volume: share of tickets; mix: intent weights multiplied; repeat: chance a ticket comes back
#   about a booking already raised; miss / recent_miss: chance of missing the SLA before and
#   within the last 30 days.
PROFILES: dict[str, dict] = {
    # Skyline, Dubai: refund-heavy, chased often, and slipping lately.
    "ME": {"volume": 1.0, "mix": {"refund_delay": 1.9, "cancellation_request": 1.3}, "repeat": 0.24, "miss": 0.13, "recent_miss": 0.24},
    # Globetrek, Mumbai (Platinum): the biggest account, and well served.
    "IN": {"volume": 1.5, "mix": {"booking_confirmation": 1.3, "supplier_no_show": 1.3}, "repeat": 0.06, "miss": 0.03, "recent_miss": 0.02},
    # Northwind, London: amendments and invoices, middling service.
    "EU": {"volume": 0.8, "mix": {"amendment_request": 1.9, "payment_issue": 1.4}, "repeat": 0.15, "miss": 0.14, "recent_miss": 0.15},
    # Lotus, Singapore: special requests and groups, a smaller account served well.
    "APAC": {"volume": 0.7, "mix": {"special_request": 2.2, "inventory_sync": 0.8}, "repeat": 0.10, "miss": 0.08, "recent_miss": 0.07},
}
DEFAULT_PROFILE = {"volume": 1.0, "mix": {}, "repeat": 0.15, "miss": 0.14, "recent_miss": 0.14}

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


# Agent replies on resolved history tickets with a booking (synthetic): each theme has one specific,
# proactive way of answering and two vague ones. The specific one is more common where the agency
# rated the ticket 4 or 5, so "learned replies" has something real to find. Deterministic (hashes).
REPLIES_SQL = """
INSERT INTO comments (agency_id, ticket_id, author_id, author_label, visibility, body, created_at)
SELECT t.agency_id, t.id, t.assignee_id, u.name, 'external',
       CASE
         WHEN t.intent = 'refund_delay' AND x.k = 0 THEN 'Hello, ' || 'I have checked booking ' || t.tboh || ' with the supplier: the refund is approved and will reach your wallet by ' || to_char(t.resolved_at + interval '1 day', 'FMDD Mon') || '. I have set a reminder and will confirm here the moment it lands.'
         WHEN t.intent = 'refund_delay' AND x.k = 1 THEN 'Hello, ' || 'We are checking the refund for ' || t.tboh || ' and will update you soon.'
         WHEN t.intent = 'refund_delay' AND x.k = 2 THEN 'Hello, ' || 'Refund for booking ' || t.tboh || ' is under process. Kindly allow some more time.'
         WHEN t.intent = 'cancellation_request' AND x.k = 0 THEN 'Hello, ' || 'Booking ' || t.tboh || ' is cancelled within the free cancellation window, so there is no charge. The full refund is on its way and should reach your wallet by ' || to_char(t.resolved_at + interval '1 day', 'FMDD Mon') || '.'
         WHEN t.intent = 'cancellation_request' AND x.k = 1 THEN 'Hello, ' || 'Cancellation request for ' || t.tboh || ' received, we will update.'
         WHEN t.intent = 'cancellation_request' AND x.k = 2 THEN 'Hello, ' || 'We have forwarded the cancellation of ' || t.tboh || ' to the supplier.'
         WHEN t.intent = 'amendment_request' AND x.k = 0 THEN 'Hello, ' || 'The change on booking ' || t.tboh || ' is done and ' || coalesce(t.hotel_name, 'The hotel') || ' has confirmed it. The updated voucher is attached; nothing else is needed from you.'
         WHEN t.intent = 'amendment_request' AND x.k = 1 THEN 'Hello, ' || 'Amendment for ' || t.tboh || ' is in process, will update shortly.'
         WHEN t.intent = 'amendment_request' AND x.k = 2 THEN 'Hello, ' || 'We have asked the supplier to change booking ' || t.tboh || '.'
         WHEN t.intent = 'booking_confirmation' AND x.k = 0 THEN 'Hello, ' || '' || coalesce(t.hotel_name, 'The hotel') || ' has confirmed booking ' || t.tboh || '; the confirmation number is on the updated voucher. The guest is all set for check-in.'
         WHEN t.intent = 'booking_confirmation' AND x.k = 1 THEN 'Hello, ' || 'We are following up with the supplier for confirmation of ' || t.tboh || '.'
         WHEN t.intent = 'booking_confirmation' AND x.k = 2 THEN 'Hello, ' || 'Booking ' || t.tboh || ' is still on request, will update.'
         WHEN t.intent = 'payment_issue' AND x.k = 0 THEN 'Hello, ' || 'I have corrected the invoice for booking ' || t.tboh || ' and reversed the duplicate charge; you will see the credit by ' || to_char(t.resolved_at + interval '1 day', 'FMDD Mon') || '.'
         WHEN t.intent = 'payment_issue' AND x.k = 1 THEN 'Hello, ' || 'Payment issue for ' || t.tboh || ' shared with our finance team.'
         WHEN t.intent = 'payment_issue' AND x.k = 2 THEN 'Hello, ' || 'We are checking the payment for ' || t.tboh || '.'
         WHEN t.intent = 'special_request' AND x.k = 0 THEN 'Hello, ' || '' || coalesce(t.hotel_name, 'The hotel') || ' has noted the request for booking ' || t.tboh || ' and confirmed it in writing; it is on the reservation for check-in.'
         WHEN t.intent = 'special_request' AND x.k = 1 THEN 'Hello, ' || 'Special request for ' || t.tboh || ' is passed to the hotel, subject to availability.'
         WHEN t.intent = 'special_request' AND x.k = 2 THEN 'Hello, ' || 'We have informed the hotel about the request for ' || t.tboh || '.'
         WHEN t.intent = 'inventory_sync' AND x.k = 0 THEN 'Hello, ' || 'The rate for booking ' || t.tboh || ' was out of date in our system. I have honoured the booked rate with the supplier, so there is nothing extra to pay.'
         WHEN t.intent = 'inventory_sync' AND x.k = 1 THEN 'Hello, ' || 'We have raised the rate mismatch for ' || t.tboh || ' with our content team.'
         WHEN t.intent = 'inventory_sync' AND x.k = 2 THEN 'Hello, ' || 'Checking the rate difference for ' || t.tboh || ' with the supplier.'
         WHEN t.intent = 'supplier_no_show' AND x.k = 0 THEN 'Hello, ' || 'I spoke to ' || coalesce(t.hotel_name, 'The hotel') || ' directly: booking ' || t.tboh || ' is now in their system and the guest can check in as planned. I will stay on this until the guest is in the room.'
         WHEN t.intent = 'supplier_no_show' AND x.k = 1 THEN 'Hello, ' || 'We are checking with the supplier about ' || t.tboh || '.'
         WHEN t.intent = 'supplier_no_show' AND x.k = 2 THEN 'Hello, ' || 'Please ask the guest to wait, we are following up with the hotel for ' || t.tboh || '.'
       END,
       t.created_at + (t.resolved_at - t.created_at) * 0.6
FROM (
    SELECT t.id,
           CASE WHEN (abs(hashtext(t.id::text || 'r')) % 100) < (CASE WHEN s.csat >= 4 THEN 70 WHEN s.csat IS NULL THEN 40 ELSE 12 END)
                THEN 0 ELSE 1 + abs(hashtext(t.id::text || 'v')) % 2 END AS k
    FROM tickets t LEFT JOIN surveys s ON s.ticket_id = t.id
    WHERE t.status IN ('resolved', 'closed') AND t.tboh IS NOT NULL AND t.assignee_id IS NOT NULL
      AND (abs(hashtext(t.id::text || 'c')) % 100) < 60
      AND NOT EXISTS (SELECT 1 FROM comments c WHERE c.ticket_id = t.id)
) x
JOIN tickets t ON t.id = x.id
JOIN users u ON u.id = t.assignee_id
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
    volumes = [PROFILES.get(region, DEFAULT_PROFILE)["volume"] for _aid, region in agencies]

    with raw_conn.cursor() as cur, cur.copy(f"COPY tickets ({', '.join(_COLUMNS)}) FROM STDIN") as cp:
        for row_no in range(n):
            age = timedelta(hours=rng.uniform(6, SPAN_DAYS * 24))
            created = now - age
            agency_id, region = rng.choices(agencies, weights=volumes)[0]
            prof = PROFILES.get(region, DEFAULT_PROFILE)
            w = weights[age.days // 7]
            intent = rng.choices(intents, weights=[w[k] * prof["mix"].get(i, 1.0) for k, i in enumerate(intents)])[0]

            pool = tboh_pool[agency_id]
            if rng.random() < NO_TBOH_SHARE:
                tboh = None
            elif pool and rng.random() < prof["repeat"]:  # repeat contact on the same booking
                tboh = rng.choice(pool)
            else:
                tboh = f"9{rng.randrange(10**6):06d}"
                pool.append(tboh)
                if len(pool) > 400:
                    pool.pop(0)

            priority = rng.choices(PRIORITIES, weights=PRIORITY_WEIGHTS)[0]
            target = PRIORITY_TARGET[priority] * (tier_factor or {}).get(agency_id, 1.0)
            due = created + target
            hotel = hotel_for(region, intent)
            miss = prof["recent_miss"] if age < timedelta(days=30) else prof["miss"]
            if hotel == WEAK_HOTEL:
                miss += WEAK_HOTEL_EXTRA_MISS  # a problem hotel makes deadlines slip whoever the agency is
            share = rng.uniform(0.1, 0.95) if rng.random() >= miss else rng.uniform(1.05, 3.0)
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
            if low:
                title = novel_title(row_no, age.days) or title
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
                    hotel,
                    supplier_for(intent),
                )
            )
    with raw_conn.cursor() as cur:
        cur.execute(LINK_HISTORY_SQL)
    return n
