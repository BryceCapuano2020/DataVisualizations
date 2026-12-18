# Throughline

Data journalism where an independent gate recomputes every statistic from the rows it ships.

## Run

```bash
AUTH_TOKEN=testtoken DATABASE=./dataviz.db go run ./cmd/server
AUTH_TOKEN=testtoken ./scripts/seed.sh
cd frontend && npm install && npm run dev
```

Open http://localhost:5173. The frontend must run on that port.

## Test

```bash
go build ./... && go vet ./... && go test ./...
python3 -m pytest core/tests -p no:randomly
python3 -m unittest discover -s catalog/tests -p "test_*.py"
python3 -m unittest discover -s agents/journalist/tests -p "test_*.py"
python3 -m unittest discover -s agents/market_research/tests -p "test_*.py"
python3 -m unittest discover -s agents/industry_forecaster/tests -p "test_*.py"
cd frontend && npx tsc --noEmit && npm run lint && npm run build && npm test
```
