/**
 * The 5-minute demo run (docs/DEMO_SCRIPT.md) driven through the real UI.
 *
 * It is a browser test in CI, a timed rehearsal locally, and with E2E_CAPTIONS=1 the script for the
 * backup video. Needs a freshly reset demo:  docker compose exec api python -m app.demo reset
 */
import { expect, test, type Page } from "@playwright/test";

const PASSWORD = process.env.OPSDESK_DEMO_PASSWORD ?? "opsdesk-demo";
const CAPTIONS = process.env.E2E_CAPTIONS === "1";
const PAUSE = Number(process.env.E2E_PAUSE_MS ?? (CAPTIONS ? 2500 : 0)); // time for a viewer to read
const timings: [string, number][] = [];

const PEOPLE = {
  skyline: "ops@skyline.demo",
  aisha: "agent07@opsdesk.demo",
  lead: "lead@opsdesk.demo",
  rohan: "agent03@opsdesk.demo",
  daniel: "em.global@opsdesk.demo",
} as const;

/** Sign in as someone: the token goes in this tab's sessionStorage, as the sign-in page does. */
async function as(page: Page, who: keyof typeof PEOPLE, path: string) {
  const res = await page.request.post("/api/auth/login", { data: { email: PEOPLE[who], password: PASSWORD } });
  expect(res.ok(), `sign-in as ${who}`).toBeTruthy();
  const { access_token } = await res.json();
  await page.goto("/");
  await page.evaluate((t) => sessionStorage.setItem("opsdesk.token", t), access_token);
  await page.goto(path);
}

/** A caption bar for the recording; nothing when captions are off. */
async function say(page: Page, text: string) {
  if (!CAPTIONS) return;
  await page.evaluate((t) => {
    let el = document.getElementById("e2e-caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "e2e-caption";
      el.style.cssText =
        "position:fixed;left:50%;bottom:18px;transform:translateX(-50%);max-width:80%;z-index:99999;" +
        "background:rgba(11,29,51,.92);color:#fff;font:500 17px/1.4 system-ui;padding:10px 18px;border-radius:10px;" +
        "box-shadow:0 6px 24px rgba(0,0,0,.25);pointer-events:none;text-align:center";
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
}

async function step(name: string, fn: () => Promise<void>) {
  const started = Date.now();
  await test.step(name, fn);
  timings.push([name, Date.now() - started]);
}

const pause = (page: Page, ms = PAUSE) => (ms ? page.waitForTimeout(ms) : Promise.resolve());

test.afterAll(() => {
  const total = timings.reduce((s, [, ms]) => s + ms, 0);
  console.log("\nStep timings (UI only, no talking):");
  for (const [name, ms] of timings) console.log(`  ${(ms / 1000).toFixed(1).padStart(5)}s  ${name}`);
  console.log(`  ${(total / 1000).toFixed(1).padStart(5)}s  total`);
});

test("the 5-minute run works end to end", async ({ page }) => {
  test.setTimeout(CAPTIONS ? 10 * 60_000 : 3 * 60_000);
  let newTicket = "";

  await step("A: Skyline raises a third ticket on 4471882", async () => {
    await as(page, "skyline", "/new");
    await say(page, "A · Linkage: Skyline writes about the same refund a third time");
    await page.getByLabel("Booking reference (TBOH)").fill("4471882");
    await page.getByLabel("Booking reference (TBOH)").blur();
    await expect(page.locator(".booking")).toContainText("Palm Crescent Resort");
    await page.getByLabel("Subject").fill("Refund not received for cancelled stay");
    await page.getByLabel("What happened?").fill("Third time asking: the refund is still not credited.");
    await expect(page.getByLabel("Intent")).toContainText("Auto-detect: Refund delay");
    await pause(page);
    await page.getByRole("button", { name: "Create ticket" }).click();
    await page.waitForURL(/\/tickets\/\d+$/);
    newTicket = page.url().split("/").pop()!;
    await expect(page.getByText("P1", { exact: true }).first()).toBeVisible();
    await say(page, "Raised to P1 by the travel clock (check-in tomorrow), and linked to the two earlier tickets");
    await pause(page);
  });

  await step("A: Aisha sees the case history", async () => {
    await as(page, "aisha", `/tickets/${newTicket}`);
    await say(page, "Aisha opens it: the case history has read every linked ticket before she replies");
    const history = page.locator(".case-history");
    await expect(history).toContainText("3 contacts");
    await expect(history).toContainText("within 48 hours");
    await pause(page, PAUSE * 2);
  });

  await step("A: Skyline's “any update?” is answered at once", async () => {
    await as(page, "skyline", "/tickets/1002");
    await say(page, "Skyline chases: “Any update?” gets an instant, factual answer; Aisha still owes a real reply");
    await page.getByPlaceholder("Write to the TBO ops desk").fill("Any update on our refund please?");
    await page.getByRole("button", { name: "Send reply" }).click();
    await expect(page.getByText("automatic update", { exact: false }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("supplier approved", { exact: false }).first()).toBeVisible();
    await pause(page, PAUSE * 2);
  });

  await step("B: the lead routes a P1 with every agent's score", async () => {
    await as(page, "lead", "/queue/triage");
    await say(page, "B · Routing: an unassigned P1 from Globetrek");
    await page.getByText("Guest refused check-in").first().click();
    await page.getByRole("button", { name: "See every agent's score" }).click();
    await expect(page.getByText("Priya Nair").first()).toBeVisible();
    await say(page, "Every agent's score: region, skill, load; unavailable and off-shift agents are never eligible");
    await pause(page, PAUSE * 2);
    await page.getByRole("button", { name: "Auto-route", exact: true }).click();
    await expect(page.getByText("Priya Nair (Agent 22)", { exact: true }).filter({ visible: true }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/why\s*·\s*0\.\d+/i).first()).toBeVisible();
    await say(page, "Auto-routed to Priya, with the reason on the ticket");
    await pause(page);
  });

  await step("C: a supplier thread survives a transfer", async () => {
    await as(page, "aisha", "/queue/mine");
    await say(page, "C · Side conversation: the supplier thread belongs to the case, not to the agent");
    await page.getByText("Booking still on request").first().click();
    await page.getByRole("tab", { name: /Supplier and hotel/ }).click();
    await expect(page.getByText("BlueWave Beds").first()).toBeVisible();
    await pause(page);
    await page.getByRole("button", { name: "Transfer" }).click();
    const transfer = page.getByLabel("Transfer to");
    await expect(transfer.locator("option", { hasText: "Priya Nair" })).toHaveCount(1);
    const priya = await transfer.locator("option", { hasText: "Priya Nair" }).getAttribute("value");
    await transfer.selectOption(priya!);
    await expect(page.getByText("Priya Nair (Agent 22)", { exact: true }).filter({ visible: true }).first()).toBeVisible({ timeout: 15_000 });
    await page.getByRole("tab", { name: /Supplier and hotel/ }).click();
    await expect(page.getByText("BlueWave Beds").filter({ visible: true }).first()).toBeVisible();
    await say(page, "Transferred to Priya: the recipients stay on the thread");
    await pause(page);
  });

  await step("D: Rohan escalates on the travel clock", async () => {
    await as(page, "rohan", "/queue/at_risk");
    await say(page, "D · Escalation: the travel clock knows the guest arrives in about an hour");
    await page.getByText("Hotel cannot find booking").first().click();
    await expect(page.locator(".card").filter({ has: page.getByRole("heading", { name: "Travel clock" }) })).toContainText(/\d+m left/);
    await pause(page);
    await page.getByRole("button", { name: "Escalate to EM" }).click();
    await page.getByLabel("Why does this need an Escalation Manager?").fill("Guest arrives within the hour and the hotel has no record of the booking.");
    await page.getByRole("button", { name: "Escalate", exact: true }).click();
    await expect(page.getByText("Escalated", { exact: false }).first()).toBeVisible({ timeout: 15_000 });
    await as(page, "daniel", "/queue/escalations");
    await say(page, "Daniel's escalation queue: this one, and Northwind's that the SLA monitor escalated by itself");
    await expect(page.getByText("Hotel cannot find booking").first()).toBeVisible();
    await pause(page, PAUSE * 2);
  });

  await step("E: insights and the 50,000-row export", async () => {
    await as(page, "lead", "/insights");
    await say(page, "E · Insights: top themes this week, with a rising one flagged");
    await expect(page.getByText("Rising").first()).toBeVisible({ timeout: 20_000 });
    await pause(page, PAUSE * 2);
    await page.goto("/export");
    await say(page, "Data export: every row, streamed in seconds");
    await page.getByRole("button", { name: "Prepare export" }).click();
    await expect(page.getByText(/[0-9],[0-9]{3} rows|[0-9]{2},[0-9]{3}/).first()).toBeVisible({ timeout: 30_000 });
    await pause(page);
  });

  await step("Close: Skyline's health and the cost of misses", async () => {
    await page.goto("/accounts");
    await say(page, "Back to Skyline: health 44, at risk and falling. The lead knows who to call this week");
    await expect(page.getByRole("heading", { name: /Agency health/ })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("Skyline Travels").first()).toBeVisible();
    await pause(page, PAUSE * 2);
    await page.goto("/pilot");
    await say(page, "And what not calling costs: the cost of misses, in rupees");
    await expect(page.getByRole("heading", { name: /Cost of misses/ })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("heading", { name: /Cost of misses/ }).scrollIntoViewIfNeeded();
    await pause(page, PAUSE * 2);
  });
});
