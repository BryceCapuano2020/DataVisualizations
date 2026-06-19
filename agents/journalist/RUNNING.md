# DataViz Pipeline — Running & Operations

> **There is no automatic schedule.** The pipeline is **not** registered as a cron job,
> GitHub Action, or recurring cloud routine. It runs **only when you trigger it by hand**,
> ad hoc. This document is how to run it on demand and the operational constraints that
> apply each time you do.

## What a run does

When you trigger it, a Claude agent runs the pipeline defined in `agents/journalist/PROMPT.md`:
identifies a current news story, fetches real datasets from the approved source list
that give the historical/data context behind it, builds a complete Story bundle,
validates it against the JSON schema, and POSTs it to the DataViz API as a draft. A
human then reviews and approves or rejects it from the admin queue.

---

## How to run it (on demand)

There is no scheduler to register. To produce a story bundle, run the pipeline yourself,
when you want one:

1. **Start the server** (so the agent has somewhere to submit):

   ```bash
   AUTH_TOKEN=<your-token> DATABASE=/path/to/dataviz.db go run ./cmd/server
   ```

2. **Open Claude Code** with the working directory set to the project root
   (`/Users/brycecapuano/PersonalProjects/DataVisualizations`), and paste the contents of
   `agents/journalist/PROMPT.md` as your prompt. The agent runs all stages and calls
   `agents/journalist/submit.py` at the end, landing a `status: "draft"` story.

3. **Review the draft** from the admin queue (see "Human review gate" below) and publish
   or reject it.

Before a real run, verify the pipeline end-to-end with a local dry run (no server needed) —
see `agents/journalist/README.md` for the full test procedure:

```bash
python3 agents/journalist/submit.py --dry-run schema/examples/example-story.json
```

If you later decide you *do* want this to run automatically, that is a deliberate choice
to register a recurring cloud routine via Claude Code's `/schedule` skill — it is
intentionally **not** set up that way today.

---

## Required environment variables

These must be set in the environment where you run the pipeline:

| Variable    | Required | Description |
|-------------|----------|-------------|
| `API_BASE`  | No       | Full base URL of the DataViz API server. Default: `http://localhost:8080`. For production, set to the server's public address (e.g. `https://api.yourdomain.com`). |
| `AUTH_TOKEN`| Yes      | Bearer token configured on the Go server (`AUTH_TOKEN` env var on the server side). The pipeline's `submit.py` sends this as `Authorization: Bearer <token>`. |

Set these in your shell profile or export them in the shell before running the scripts.

---

## Billing and auth constraints

**Do NOT set `ANTHROPIC_API_KEY`.**

The pipeline authenticates via your Claude subscription's OAuth flow. Setting
`ANTHROPIC_API_KEY` in the environment bypasses the subscription and routes all agent
calls through the Anthropic API at full pay-per-token rates. This is the documented
cause of large unexpected charges. Leave it unset.

Runs draw from the **Agent SDK credit pool** (~$20/month on Claude Pro), which
is separate from the interactive subscription. Because runs are manual, cost is bounded
by how often you choose to run; keeping each run lean and mechanical (tight prompt, fixed
sources, strict schema) keeps every run cheap.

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

## How often to run

Entirely up to you — there is no fixed cadence and no timer. Each run produces one story
bundle. A wider gap between runs means a larger pool of recent data to draw from, so the
agent can be more selective about what is genuinely interesting, and keeps Agent SDK credit
usage comfortable. Run more often when quality is consistently high and the review burden is
low; run less often if costs become a concern.
