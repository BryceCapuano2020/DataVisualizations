/*
DataViz API Server
==================

Environment variables
  PORT        TCP port to listen on (default: 8080)
  DATABASE    Path to the SQLite database file (default: dataviz.db)
  AUTH_TOKEN  Bearer token required for write/admin endpoints. If unset,
              protected endpoints will return 500 and a warning is logged.

Running locally
  AUTH_TOKEN=secret PORT=8080 DATABASE=./dataviz.db go run ./cmd/server

Smoke-testing
  See scripts/seed.sh for a curl example that POSTs the example story.
*/

package main

import (
	"dataviz/internal/api"
	"dataviz/internal/store"
	"log"
	"net/http"
	"os"
)

func main() {
	port := envOr("PORT", "8080")
	dsn := envOr("DATABASE", "dataviz.db")
	authToken := os.Getenv("AUTH_TOKEN")

	if authToken == "" {
		log.Println("WARNING: AUTH_TOKEN is not set. All protected endpoints will be unavailable.")
	}

	st, err := store.New(dsn)
	if err != nil {
		log.Fatalf("open store: %v", err)
	}
	defer st.Close()

	handler := api.Handler(st, authToken)

	addr := ":" + port
	log.Printf("DataViz API listening on %s (db: %s)", addr, dsn)
	if err := http.ListenAndServe(addr, handler); err != nil {
		log.Fatalf("listen: %v", err)
	}
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
