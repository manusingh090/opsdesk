export const TIER_LABEL: Record<string, string> = { platinum: "Platinum", gold: "Gold", silver: "Silver" };

/** An agency's account tier. ``quiet`` hides silver (the standard tier) in busy lists. */
export function TierBadge({ tier, quiet = false }: { tier: string | null | undefined; quiet?: boolean }) {
  if (!tier || (quiet && tier === "silver")) return null;
  return (
    <span className={`tier tier-${tier}`} title={`${TIER_LABEL[tier] ?? tier} account: SLA targets scaled for this tier`}>
      {TIER_LABEL[tier] ?? tier}
    </span>
  );
}

export const hours = (h: number) => (h < 1 ? `${Math.round(h * 60)}m` : `${Number(h.toFixed(1))}h`);
