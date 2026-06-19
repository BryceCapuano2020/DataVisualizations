/*
DataViz API Server
==================

Environment variables
  PORT        TCP port to listen on (default: 8080)
  DATABASE    Path to the SQLite database file (default: dataviz.db)
  AUTH_TOKEN  Bearer token required for write/admin endpoints. If unset,
              the server refuses to start.
  CORS_ALLOWED_ORIGIN
              Comma-separated allowlist of browser origins permitted by CORS
              (exact match, no wildcards). If unset, defaults to the local
              frontend dev origin http://localhost:5173.

Running locally
  AUTH_TOKEN=secret PORT=8080 DATABASE=./dataviz.db go run ./cmd/server

Deploying
  Set CORS_ALLOWED_ORIGIN to your frontend origin, e.g.
  CORS_ALLOWED_ORIGIN=https://app.example.com (or a comma-separated list).

Smoke-testing
  See scripts/seed.sh for a curl example that POSTs the example story.
*/

package main

import (
	"context"
	"dataviz/internal/api"
	"dataviz/internal/store"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"
)

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

func run() error {
	port := envOr("PORT", "8080")
	dsn := envOr("DATABASE", "dataviz.db")
	authToken := os.Getenv("AUTH_TOKEN")
	allowedOrigins := parseOrigins(os.Getenv("CORS_ALLOWED_ORIGIN"))

	st, err := store.New(dsn)
	if err != nil {
		return fmt.Errorf("open store: %w", err)
	}
	defer st.Close()

	handler := api.Handler(st, authToken, allowedOrigins...)

	srv := &http.Server{
		Addr:              ":" + port,
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
	}

	// Trap SIGINT/SIGTERM for graceful shutdown.
	quit := make(chan os.Signal, 1)
	signal.Notify(quit, syscall.SIGINT, syscall.SIGTERM)

	serverErr := make(chan error, 1)
	go func() {
		log.Printf("DataViz API listening on :%s (db: %s)", port, dsn)
		if err := srv.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
			serverErr <- err
		}
		close(serverErr)
	}()

	select {
	case err := <-serverErr:
		return fmt.Errorf("listen: %w", err)
	case sig := <-quit:
		log.Printf("received %s, shutting down gracefully", sig)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	if err := srv.Shutdown(ctx); err != nil {
		return fmt.Errorf("shutdown: %w", err)
	}
	log.Println("server stopped")
	return nil
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

// parseOrigins splits a comma-separated CORS origin list, trimming whitespace
// and dropping empties. Returns nil when the input is empty so api.Handler
// applies its localhost dev default.
func parseOrigins(raw string) []string {
	var origins []string
	for _, part := range strings.Split(raw, ",") {
		if o := strings.TrimSpace(part); o != "" {
			origins = append(origins, o)
		}
	}
	return origins
}
