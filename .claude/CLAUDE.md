**PRIMARY REQUEST**
ONE OPUS SUBAGENT PER COMMIT (OPUS for writing code and orchestration only!)
Prioritize spawning out lightweight subagents (haiku, sonnet, or opus depending on task complexity) for routine work and codebase discovery whenever possible in order to keep orchestrator context lean.

## Version control (maintain it — don't let it lapse)

This repo is git-tracked (`main` → `origin` on GitHub). Keep history clean and meaningful:

- **Commit discrete units of work.** One commit = one self-contained feature or fix. Don't bundle unrelated changes; don't split one logical change across commits. If a task touches several concerns, make several commits.
- **Commit as you go, not in one dump at the end.** When a feature/fix is complete and verified, commit it before moving to the next.
- **Never commit on a denied/unfinished change.** Build (and where it matters, UI-verify per above) before committing.
- **Trunk-based: commit straight to `main`, no PRs, no feature branches.** Push commits to `origin` as you make them to keep `origin/main` current. Because every commit lands on the trunk, keep each one self-contained and working — build/verify before committing so `main` stays releasable.
- **Keep regenerable artifacts out of history** (already gitignored: `verification/`, `catalog/data/`, `*.db`, `node_modules/`, `__pycache__/`, root `bundle.json`). Verify `git status`/staged set before committing so nothing bulky or secret slips in.
- **Messages:** concise imperative subject describing the change + why; end commit messages with the `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>` trailer.
- **`git rm --cached` + `git commit -- <pathspec>` silently no-ops the untrack.** A pathspec commit (`--only` mode) commits the *working-tree* state of those paths, so a still-on-disk file overrides the staged deletion → "nothing to commit." To commit a `--cached` removal, stage it then `git commit` with NO pathspec (commits the index).

## Style Guide
Keep it concise. FAANG Production grade.
Think reusable, flexible, clean, easy to read.
Keep comments concise, strong word efficency
Less is more. Always think through this checklist before implementing:
1. Does this need to exist?   → no: skip it (and call out the choice)
2. Stdlib does it?            → use it
3. Native platform feature?   → use it
4. Installed dependency?      → use it
5. Only then: write the feature

**Golden rule:** The code you touch should improve as you build

## Browser / UI verification (you have this capability)

A passing `npm run build` only proves the frontend compiles — it does NOT prove pages render or that Vega charts actually draw. You CAN verify the running UI in a real browser, so do it whenever a UI change matters:

- **How:** drive headless Chrome via Playwright. Playwright + a Chromium build are installed permanently in this environment. A reusable harness lives at `scripts/verify-ui.mjs` — it boots nothing itself; start the Go server and Vite dev server first, then run it.
- **Typical flow:** start backend (`AUTH_TOKEN=testtoken DATABASE=/tmp/dataviz-verify.db go run ./cmd/server`), seed+publish the example story, start `cd frontend && npm run dev`, then `node scripts/verify-ui.mjs`. It screenshots home / story / review into `verification/*.png`, asserts charts rendered (svg/canvas with non-zero size), and tallies console/page errors.
- **Always look at the screenshots yourself** (Read the PNGs) — don't just trust assertions. Confirm charts show real plotted data, sourcing is visible, and nothing is blank/broken.
- If a system Chrome is needed instead of the bundled Chromium, it's at `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` (Playwright `channel: 'chrome'`).