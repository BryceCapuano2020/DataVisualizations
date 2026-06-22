// Package api wires HTTP handlers, auth middleware, and CORS for the DataViz backend.
package api

import (
	"context"
	"crypto/subtle"
	"dataviz/internal/store"
	"dataviz/internal/validate"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
)

// Store is the consumer-side interface the api package depends on.
// The concrete *store.Store satisfies it.
type Store interface {
	Create(ctx context.Context, id, slug, title, dek string, topicTags []string, bundle json.RawMessage) error
	GetBySlug(ctx context.Context, slug string) (json.RawMessage, string, error)
	GetByID(ctx context.Context, id string) (json.RawMessage, string, error)
	ListPublished(ctx context.Context, tagFilter string, limit int) ([]store.StorySummary, error)
	ListDrafts(ctx context.Context) ([]store.StorySummary, error)
	Publish(ctx context.Context, id string) error
	Reject(ctx context.Context, id string) error
	PingContext(ctx context.Context) error
	Close() error
}

// defaultAllowedOrigin is the local frontend dev origin. CORS allows it unless
// the caller supplies an explicit allowlist (see Handler / CORS_ALLOWED_ORIGIN).
const defaultAllowedOrigin = "http://localhost:5173"

// Handler returns the fully-configured http.Handler (router + middleware).
//
// allowedOrigins is the CORS allowlist; if empty, it defaults to the local
// frontend dev origin (http://localhost:5173). Origins are matched exactly —
// no wildcards — so the security posture is preserved for real deployments.
func Handler(st Store, authToken string, allowedOrigins ...string) http.Handler {
	if authToken == "" {
		log.Fatal("AUTH_TOKEN is not set; refusing to start with unprotected write endpoints")
	}

	if len(allowedOrigins) == 0 {
		allowedOrigins = []string{defaultAllowedOrigin}
	}
	originSet := make(map[string]struct{}, len(allowedOrigins))
	for _, o := range allowedOrigins {
		if o != "" {
			originSet[o] = struct{}{}
		}
	}

	mux := http.NewServeMux()

	// Public endpoints.
	mux.HandleFunc("GET /api/healthz", handleHealthz(st))
	mux.HandleFunc("GET /api/stories", handleListPublished(st))
	mux.HandleFunc("GET /api/stories/{slug}", handleGetStory(st))
	mux.HandleFunc("GET /api/schema", handleSchema())

	// Protected endpoints — wrapped with auth middleware.
	auth := requireBearer(authToken)
	mux.Handle("POST /api/stories", auth(handleCreateStory(st)))
	mux.Handle("POST /api/stories/{id}/publish", auth(handlePublish(st)))
	mux.Handle("POST /api/stories/{id}/reject", auth(handleReject(st)))
	mux.Handle("GET /api/admin/drafts", auth(handleListDrafts(st)))
	mux.Handle("GET /api/admin/drafts/{id}", auth(handleGetDraft(st)))

	return recoverMiddleware(loggingMiddleware(corsMiddleware(originSet, mux)))
}

// corsMiddleware adds explicit CORS headers for origins in the allowlist and
// handles pre-flight OPTIONS requests. Matching is exact (no wildcards), so an
// unknown origin receives no Access-Control-Allow-Origin header.
func corsMiddleware(allowed map[string]struct{}, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := r.Header.Get("Origin")
		if _, ok := allowed[origin]; ok && origin != "" {
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type")
			w.Header().Set("Vary", "Origin")
		}
		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, r)
	})
}

// requireBearer returns middleware that enforces a Bearer token. If authToken
// is empty the middleware still runs but always rejects (misconfiguration guard).
func requireBearer(authToken string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if authToken == "" {
				writeError(w, http.StatusInternalServerError, "server auth token not configured")
				return
			}
			header := r.Header.Get("Authorization")
			token, ok := strings.CutPrefix(header, "Bearer ")
			if !ok || subtle.ConstantTimeCompare([]byte(token), []byte(authToken)) != 1 {
				writeError(w, http.StatusUnauthorized, "invalid or missing bearer token")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// recoverMiddleware catches panics, logs a stack trace, and returns 500.
func recoverMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if rec := recover(); rec != nil {
				buf := make([]byte, 64<<10)
				n := runtime.Stack(buf, false)
				log.Printf("PANIC: %v\n%s", rec, buf[:n])
				writeError(w, http.StatusInternalServerError, "internal server error")
			}
		}()
		next.ServeHTTP(w, r)
	})
}

// statusRecorder wraps ResponseWriter to capture the status code for logging.
type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (sr *statusRecorder) WriteHeader(code int) {
	sr.status = code
	sr.ResponseWriter.WriteHeader(code)
}

// loggingMiddleware logs method, path, status code, and elapsed time for each request.
func loggingMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		rec := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(rec, r)
		log.Printf("%s %s %d %s", r.Method, r.URL.Path, rec.status, time.Since(start))
	})
}

// --- handlers ---

func handleHealthz(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if err := st.PingContext(r.Context()); err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "unhealthy", "error": err.Error()})
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	}
}

// handleSchema serves the JSON Schema embedded in THIS binary, byte-for-byte.
// Public (unauthenticated): the schema is not a secret and journalist tooling
// needs it pre-auth to validate a bundle against the schema the binary actually
// enforces, so dry-run "green" means the live POST is green too.
func handleSchema() http.HandlerFunc {
	body := validate.SchemaBytes()
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(body)
	}
}

func handleCreateStory(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		r.Body = http.MaxBytesReader(w, r.Body, 2<<20) // 2 MiB

		var raw json.RawMessage
		if err := json.NewDecoder(r.Body).Decode(&raw); err != nil {
			var maxErr *http.MaxBytesError
			if errors.As(err, &maxErr) {
				writeError(w, http.StatusRequestEntityTooLarge, "request body too large (max 2 MiB)")
				return
			}
			writeError(w, http.StatusBadRequest, "invalid JSON body: "+err.Error())
			return
		}

		story, err := validate.Bundle(raw)
		if err != nil {
			var ve *validate.ValidationError
			if errors.As(err, &ve) {
				writeJSON(w, http.StatusBadRequest, map[string]any{
					"error":  "validation failed",
					"detail": ve.Errors,
				})
				return
			}
			writeError(w, http.StatusBadRequest, err.Error())
			return
		}

		id := uuid.New().String()
		if err := st.Create(r.Context(), id, story.Slug, story.Title, story.Dek, story.TopicTags, raw); err != nil {
			if errors.Is(err, store.ErrSlugConflict) {
				writeError(w, http.StatusConflict, fmt.Sprintf("slug %q already exists", story.Slug))
				return
			}
			log.Printf("store.Create: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to store story")
			return
		}

		writeJSON(w, http.StatusCreated, map[string]string{
			"id":   id,
			"slug": story.Slug,
		})
	}
}

func handlePublish(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")
		if err := st.Publish(r.Context(), id); err != nil {
			if errors.Is(err, store.ErrNotFound) {
				writeError(w, http.StatusNotFound, "story not found")
				return
			}
			log.Printf("store.Publish: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to publish story")
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "published"})
	}
}

func handleReject(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")
		if err := st.Reject(r.Context(), id); err != nil {
			switch {
			case errors.Is(err, store.ErrNotFound):
				writeError(w, http.StatusNotFound, "story not found")
			case errors.Is(err, store.ErrNotDraft):
				writeError(w, http.StatusConflict, "only drafts can be rejected")
			default:
				log.Printf("store.Reject: %v", err)
				writeError(w, http.StatusInternalServerError, "failed to reject story")
			}
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "rejected"})
	}
}

func handleListPublished(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		tag := r.URL.Query().Get("tag")
		limitStr := r.URL.Query().Get("limit")
		limit := 0
		if limitStr != "" {
			n, err := strconv.Atoi(limitStr)
			if err != nil || n < 1 {
				writeError(w, http.StatusBadRequest, "limit must be a positive integer")
				return
			}
			limit = n
		}
		stories, err := st.ListPublished(r.Context(), tag, limit)
		if err != nil {
			log.Printf("store.ListPublished: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to list stories")
			return
		}
		writeJSON(w, http.StatusOK, stories)
	}
}

func handleGetStory(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		bundle, status, err := st.GetBySlug(r.Context(), slug)
		if err != nil {
			if errors.Is(err, store.ErrNotFound) {
				writeError(w, http.StatusNotFound, "story not found")
				return
			}
			log.Printf("store.GetBySlug: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to retrieve story")
			return
		}
		if status != "published" {
			writeError(w, http.StatusNotFound, "story not found")
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(bundle)
	}
}

func handleListDrafts(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		drafts, err := st.ListDrafts(r.Context())
		if err != nil {
			log.Printf("store.ListDrafts: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to list drafts")
			return
		}
		writeJSON(w, http.StatusOK, drafts)
	}
}

func handleGetDraft(st Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")
		bundle, status, err := st.GetByID(r.Context(), id)
		if err != nil {
			if errors.Is(err, store.ErrNotFound) {
				writeError(w, http.StatusNotFound, "draft not found")
				return
			}
			log.Printf("store.GetByID: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to retrieve draft")
			return
		}
		if status != "draft" {
			writeError(w, http.StatusNotFound, "draft not found")
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(bundle)
	}
}

// --- helpers ---

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	if err := json.NewEncoder(w).Encode(v); err != nil {
		log.Printf("writeJSON encode: %v", err)
	}
}

func writeError(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}
