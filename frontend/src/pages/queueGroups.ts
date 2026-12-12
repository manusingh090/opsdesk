import type { TicketSummary } from "../api/types";

export interface BookingGroup {
  key: string;
  lead: TicketSummary; // the first ticket in the list's own order (most urgent, or newest in "All tickets")
  rest: TicketSummary[];
}

/**
 * One row per booking: tickets from the same agency on the same TBOH collapse under the
 * first of them, which keeps its place in the list. Tickets without a TBOH stay on their own.
 */
export function groupByBooking(items: TicketSummary[]): BookingGroup[] {
  const groups: BookingGroup[] = [];
  const byKey = new Map<string, BookingGroup>();
  for (const t of items) {
    const key = t.tboh ? `${t.agency_id}:${t.tboh}` : `ticket:${t.id}`;
    const existing = byKey.get(key);
    if (existing) {
      existing.rest.push(t);
    } else {
      const g = { key, lead: t, rest: [] };
      byKey.set(key, g);
      groups.push(g);
    }
  }
  return groups;
}
