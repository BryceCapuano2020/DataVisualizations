# DataViz Pipeline — Scheduling & Operations

## What the scheduled routine does

On each scheduled run, a Claude agent runs the pipeline defined in `agents/journalist/PROMPT.md`:
identifies a current news story, fetches real datasets from the approved source list
that give the historical/data context behind it, builds a complete Story bundle,
validates it against the JSON schema, and POSTs it to the DataViz API as a draft. A
human then reviews and approves or rejects it from the admin queue.

---

## How to register the schedule

Use Claude Code's `/schedule` skill to register a recurring cloud routine:

```
/schedule
```

When prompted, supply:
- **Prompt file:** `agents/journalist/PROMPT.md` (or paste its contents as the routine's prompt).
- **Schedule:** a cron expression of your choosing — example: `0 9 * * 1,4` (runs
  Monday and Thursday at 09:00 UTC; pick whichever days/times suit your review workflow).
- **Working directory:** `/Users/brycecapuano/PersonalProjects/DataVisualizations`

> Note: Do NOT actually register a schedule until the server is running and you have
> verified the pipeline with a local dry run. See `agents/journalist/README.md` for the test
> procedure.

---

## Required environment variables

These must be set in the environment where the scheduled routine runs:

| Variable    | Required | Description |
|-------------|----------|-------------|
| `API_BASE`  | No       | Full base URL of the DataViz API server. Default: `http://localhost:8080`. For production, set to the server's public address (e.g. `https://api.yourdomain.com`). |
| `AUTH_TOKEN`| Yes      | Bearer token configured on the Go server (`AUTH_TOKEN` env var on the server side). The pipeline's `submit.py` sends this as `Authorization: Bearer <token>`. |

Set these in your shell profile, in the scheduled routine's environment configuration,
or in a `.env` file that the agent sources before running the scripts.

---

## Billing and auth constraints

**Do NOT set `ANTHROPIC_API_KEY`.**

The scheduled routine authenticates via your Claude subscription's OAuth flow. Setting
`ANTHROPIC_API_KEY` in the environment bypasses the subscription and routes all agent
calls through the Anthropic API at full pay-per-token rates. This is the documented
cause of large unexpected charges. Leave it unset.

The routine draws from the **Agent SDK credit pool** (~$20/month on Claude Pro), which
is separate from the interactive subscription. At a modest run frequency (on the order
of ~8–9 runs/month with the example cron), with each run kept lean and mechanical (tight
prompt, fixed sources, strict schema), runs comfortably stay within this budget.

If you intentionally want API billing (e.g. you have a separate API account), you may
set `ANTHROPIC_API_KEY` — but this is a deliberate choice, not the default.

---

## Human review gate

Every story the pipeline submits lands as `status: "draft"`. Nothing goes public
automatically.

To review the queue:

```bash
# List drafts (requires AUTH_TOKEN)
curl -H "Authorization: Bearer $AUTH_TOKEN" $API_BASE/api/admin/drafts
```

To approve a draft:

```bash
curl -X POST -H "Authorization: Bearer $AUTH_TOKEN" $API_BASE/api/stories/<id>/publish
```

To reject a draft:

```bash
curl -X POST -H "Authorization: Bearer $AUTH_TOKEN" $API_BASE/api/stories/<id>/reject
```

This review gate is intentional. The pipeline is designed to be a high-quality first
pass, not a fully autonomous publisher. A human still decides what goes public.

---

## Tuning the run frequency

The run frequency is entirely up to the operator — set it in the cron expression. There
is no fixed publishing cadence; the agent produces one story bundle each time it runs.
Considerations when choosing how often to run:
- A wider inter-run window means a larger pool of recent data to draw from, so the
  agent can be more selective about what is genuinely interesting.
- It keeps the Agent SDK credit usage comfortable.

If story quality is consistently high and the review burden is low, you can run more
often. If costs become a concern, run less often.
