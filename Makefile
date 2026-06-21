# Makefile — local dev + test for Throughline (no Docker, no deployment)
# All targets are local-only. Override vars: AUTH_TOKEN, DATABASE, PORT, PYTHON.

PYTHON    ?= python3
AUTH_TOKEN ?= testtoken
DATABASE  ?= ./dataviz.db
PORT      ?= 8080

.DEFAULT_GOAL := help
.PHONY: help install build backend frontend seed dev \
        test test-go test-py test-frontend test-eval \
        eval verify-ui clean

# ── Self-documenting help ────────────────────────────────────────────────────
help:
	@printf "\nTargets:\n"
	@printf "  %-16s %s\n" install      "go mod download + npm install"
	@printf "  %-16s %s\n" build        "compile Go binary + frontend assets"
	@printf "  %-16s %s\n" backend      "run Go server (AUTH_TOKEN / DATABASE / PORT overridable)"
	@printf "  %-16s %s\n" frontend     "run Vite dev server — MUST serve :5173 (CORS)"
	@printf "  %-16s %s\n" seed         "seed example story (server must be up)"
	@printf "  %-16s %s\n" dev          "print 3-terminal dev instructions"
	@printf "  %-16s %s\n" test         "run full test matrix (go + py + frontend)"
	@printf "  %-16s %s\n" test-go      "go build / vet / test"
	@printf "  %-16s %s\n" test-py      "all Python suites (per-directory; core is ~3.5 min)"
	@printf "  %-16s %s\n" test-frontend "tsc + lint + build + vitest"
	@printf "  %-16s %s\n" test-eval    "adversarial self-test (eval/run_eval.py)"
	@printf "  %-16s %s\n" eval         "alias for test-eval"
	@printf "  %-16s %s\n" verify-ui    "Playwright UI verification (both servers + seed required)"
	@printf "  %-16s %s\n" clean        "remove bin/ and frontend/dist/"
	@printf "\nOverridable vars (defaults shown):\n"
	@printf "  PYTHON=%-10s  AUTH_TOKEN=%-12s  DATABASE=%-18s  PORT=%s\n" \
	        "$(PYTHON)" "$(AUTH_TOKEN)" "$(DATABASE)" "$(PORT)"
	@printf "\nExample:\n"
	@printf "  PYTHON=/opt/homebrew/bin/python3 make test-py\n\n"

# ── Dependencies ─────────────────────────────────────────────────────────────
install:
	go mod download
	cd frontend && npm install

# ── Build ────────────────────────────────────────────────────────────────────
build:
	go build -o bin/server ./cmd/server
	cd frontend && npm run build

# ── Dev servers ──────────────────────────────────────────────────────────────
backend:
	AUTH_TOKEN=$(AUTH_TOKEN) DATABASE=$(DATABASE) PORT=$(PORT) go run ./cmd/server

# Vite dev server — must stay on :5173; CORS is hard-coded to that origin.
frontend:
	cd frontend && npm run dev

seed:
	AUTH_TOKEN=$(AUTH_TOKEN) ./scripts/seed.sh

# dev: print clear 3-terminal instructions (background+trap approach too fragile
# across make shells; explicit terminals are unambiguous and match the README).
dev:
	@printf "\n3-terminal local dev setup:\n\n"
	@printf "  Terminal 1 — backend:\n"
	@printf "    make backend\n\n"
	@printf "  Terminal 2 — seed (once backend is up):\n"
	@printf "    make seed\n\n"
	@printf "  Terminal 3 — frontend (MUST be :5173 for CORS):\n"
	@printf "    make frontend\n\n"
	@printf "Then open http://localhost:5173  |  Review: /review (token: $(AUTH_TOKEN))\n\n"

# ── Tests ─────────────────────────────────────────────────────────────────────
test: test-go test-py test-frontend

test-go:
	go build ./... && go vet ./... && go test ./...

# Python suites must run per-directory — they share the package name 'tests'
# and a combined rootdir collect would collide.
# core/tests mixes unittest + pure-pytest → must use pytest.
# All agent/catalog suites are stdlib unittest → use unittest discover.
# core/tests runs bootstraps; ~3.5 min is expected.
test-py:
	$(PYTHON) -m pytest core/tests -p no:randomly
	$(PYTHON) -m unittest discover -s catalog/tests                   -p "test_*.py"
	$(PYTHON) -m unittest discover -s agents/journalist/tests         -p "test_*.py"
	$(PYTHON) -m unittest discover -s agents/market_research/tests    -p "test_*.py"
	$(PYTHON) -m unittest discover -s agents/industry_forecaster/tests -p "test_*.py"

test-frontend:
	cd frontend && npx tsc --noEmit && npm run lint && npm run build && npm test

test-eval: eval

eval:
	$(PYTHON) eval/run_eval.py

# ── Browser / UI verification ─────────────────────────────────────────────────
# Requires both servers running and a story seeded (make backend + make seed + make frontend).
verify-ui:
	node scripts/verify-ui.mjs

# ── Clean ─────────────────────────────────────────────────────────────────────
clean:
	rm -rf bin/ frontend/dist/
