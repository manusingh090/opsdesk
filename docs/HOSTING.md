# Turning on the AI, and sharing a link

Both are optional. Everything in the demo works without them: with no AI key the built-in
classifier reads emails, and the panel can watch the demo on your screen.

## 1. Turn on the AI (about 5 minutes)

OpsDesk talks to models through [OpenRouter](https://openrouter.ai), which gives one key for
many providers.

1. Create an OpenRouter account, add a little credit, and create an API key.
2. Pick a chat model that supports structured outputs on
   [openrouter.ai/models](https://openrouter.ai/models) (filter by "structured outputs").
   A fast, inexpensive model is right: triage, drafts and summaries are short calls.
3. In `.env` (never commit it), set:

   ```
   OPSDESK_LLM_API_KEY=<your key>
   OPSDESK_LLM_MODEL=<the model id, e.g. provider/model-name>
   ```

   For a model without "thinking", also set `OPSDESK_LLM_REASONING_EFFORT=` (empty).
   The daily guard rails are already on: `OPSDESK_LLM_DAILY_BUDGET_USD=2` and
   `OPSDESK_LLM_DAILY_CALL_LIMIT=500`.
4. Restart the API and check it with one real call:

   ```powershell
   docker compose up -d api
   docker compose exec api python -m app.demo ai
   ```

   It prints ✓ with the intent, urgency and summary the model read from a sample complaint, and
   today's spend. A ✗ line says what to fix: an empty setting, the kill switch, the key or
   credit, a timeout, or a model whose answers don't fit the schema.

What it turns on: AI triage of incoming emails, translation both ways, the AI handover and case
summaries, reply drafts, and matching similar cases by meaning. Email addresses, phone numbers
and passport numbers are masked before any text leaves OpsDesk. Every call is logged with its
cost, and today's total shows on the Automations page. Reading, translation, the handover summary
and case history each have a kill switch there; drafts and similar cases stop when the key is
removed.

## 2. Share a link

### Option A: a tunnel from this laptop (no server, about 2 minutes)

Good for judging day: the app keeps running on your machine, and a tunnel gives it a public
https address. [Cloudflare's quick tunnels](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/)
need no account:

```powershell
winget install --id Cloudflare.cloudflared
cloudflared tunnel --url http://localhost:8080
```

It prints an `https://<random>.trycloudflare.com` address. Share that. Live updates (WebSocket)
work through it. The address changes every time you start the tunnel, and it stops when the
laptop sleeps.

### Option B: a small server (stays up)

Any Linux VM with 2 GB of memory and Docker works (any cloud provider's smallest general VM).

```sh
git clone https://github.com/manusingh090/opsdesk.git && cd opsdesk
cp .env.example .env    # then set new secrets, see below
docker compose up -d --build
docker compose exec api python -m app.demo reset
```

Put https in front of port 8080, for example with [Caddy](https://caddyserver.com):
`caddy reverse-proxy --from your.domain --to localhost:8080`, and open only ports 80 and 443
in the VM's firewall.

### Before you share any link

- **New secrets.** In `.env`, give `OPSDESK_DB_ADMIN_PASSWORD`, `OPSDESK_DB_APP_PASSWORD` and
  `OPSDESK_JWT_SECRET` fresh random values (`openssl rand -hex 32`).
- **A new demo password.** `OPSDESK_DEMO_PASSWORD` defaults to the one in the README, which
  anyone can read. Change it and give it only to the people you share the link with.
- **Demo mode** (`OPSDESK_DEMO_MODE=true`) lists the demo accounts on the sign-in page and
  turns on the test email sender. That is handy for judges, but it shows the account emails to
  anyone with the link. Set it to `false` if the link goes beyond the panel.
- Database and API ports listen on the machine itself only; the link reaches nginx on 8080,
  which adds the browser security headers. Wrong-password limits apply per address. Behind a
  tunnel every visitor comes from the tunnel's address, so 50 wrong passwords in 15 minutes
  from all visitors together pause sign-ins briefly.
- Reset the data before the session: `docker compose exec api python -m app.demo reset`.
