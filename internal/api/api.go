// Package api wires HTTP handlers, auth middleware, and CORS for the DataViz backend.
package api

import (
	"crypto/subtle"
	"dataviz/internal/store"
	"dataviz/internal/validate"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"strconv"
	"strings"

	"github.com/google/uuid"
)

// Handler returns the fully-configured http.Handler (router + middleware).
func Handler(st *store.Store, authToken string) http.Handler {
	mux := http.NewServeMux()

	// Public endpoints.
	mux.HandleFunc("GET /api/healthz", handleHealthz)
	mux.HandleFunc("GET /api/stories", handleListPublished(st))
	mux.HandleFunc("GET /api/stories/{slug}", handleGetStory(st))

	// Protected endpoints — wrapped with auth middleware.
	auth := requireBearer(authToken)
	mux.Handle("POST /api/stories", auth(handleCreateStory(st)))
	mux.Handle("POST /api/stories/{id}/publish", auth(handlePublish(st)))
	mux.Handle("POST /api/stories/{id}/reject", auth(handleReject(st)))
	mux.Handle("GET /api/admin/drafts", auth(handleListDrafts(st)))
	mux.Handle("GET /api/admin/drafts/{id}", auth(handleGetDraft(st)))

	return corsMiddleware(mux)
}

// corsMiddleware adds permissive-but-explicit CORS headers for the frontend
// dev origin and handles pre-flight OPTIONS requests.
func corsMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := r.Header.Get("Origin")
		if origin == "http://localhost:5173" {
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

// --- handlers ---

func handleHealthz(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte(`{"status":"ok"}`))
}

func handleCreateStory(st *store.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var raw json.RawMessage
		if err := json.NewDecoder(r.Body).Decode(&raw); err != nil {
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
		if err := st.Create(id, story.Slug, story.Title, story.Dek, story.TopicTags, raw); err != nil {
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

func handlePublish(st *store.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")
		if err := st.Publish(id); err != nil {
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

func handleReject(st *store.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")
		if err := st.Reject(id); err != nil {
			if errors.Is(err, store.ErrNotFound) {
				writeError(w, http.StatusNotFound, "story not found")
				return
			}
			log.Printf("store.Reject: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to reject story")
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"status": "rejected"})
	}
}

func handleListPublished(st *store.Store) http.HandlerFunc {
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
		stories, err := st.ListPublished(tag, limit)
		if err != nil {
			log.Printf("store.ListPublished: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to list stories")
			return
		}
		writeJSON(w, http.StatusOK, stories)
	}
}

func handleGetStory(st *store.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		bundle, status, err := st.GetBySlug(slug)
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

func handleListDrafts(st *store.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		drafts, err := st.ListDrafts()
		if err != nil {
			log.Printf("store.ListDrafts: %v", err)
			writeError(w, http.StatusInternalServerError, "failed to list drafts")
			return
		}
		writeJSON(w, http.StatusOK, drafts)
	}
}

func handleGetDraft(st *store.Store) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")
		bundle, status, err := st.GetByID(id)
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
