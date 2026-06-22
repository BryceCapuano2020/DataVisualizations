package api

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"dataviz/internal/store"
	"dataviz/internal/validate"
)

// fakeStore is a test double implementing the Store interface.
type fakeStore struct {
	stories   map[string]json.RawMessage // id -> bundle
	slugs     map[string]string          // slug -> id
	status    map[string]string          // id -> status
	published []store.StorySummary       // returned verbatim by ListPublished
	pingErr   error
}

func newFakeStore() *fakeStore {
	return &fakeStore{
		stories: make(map[string]json.RawMessage),
		slugs:   make(map[string]string),
		status:  make(map[string]string),
	}
}

func (f *fakeStore) Create(ctx context.Context, id, slug, title, dek string, tags []string, bundle json.RawMessage) error {
	if _, exists := f.slugs[slug]; exists {
		return store.ErrSlugConflict
	}
	f.stories[id] = bundle
	f.slugs[slug] = id
	f.status[id] = "draft"
	return nil
}

func (f *fakeStore) GetBySlug(ctx context.Context, slug string) (json.RawMessage, string, error) {
	id, ok := f.slugs[slug]
	if !ok {
		return nil, "", store.ErrNotFound
	}
	return f.stories[id], f.status[id], nil
}

func (f *fakeStore) GetByID(ctx context.Context, id string) (json.RawMessage, string, error) {
	b, ok := f.stories[id]
	if !ok {
		return nil, "", store.ErrNotFound
	}
	return b, f.status[id], nil
}

func (f *fakeStore) ListPublished(ctx context.Context, tag string, limit int) ([]store.StorySummary, error) {
	return f.published, nil
}

func (f *fakeStore) ListDrafts(ctx context.Context) ([]store.StorySummary, error) {
	return []store.StorySummary{}, nil
}

func (f *fakeStore) Publish(ctx context.Context, id string) error {
	if _, ok := f.status[id]; !ok {
		return store.ErrNotFound
	}
	f.status[id] = "published"
	return nil
}

func (f *fakeStore) Reject(ctx context.Context, id string) error {
	status, ok := f.status[id]
	if !ok {
		return store.ErrNotFound
	}
	if status != "draft" {
		return store.ErrNotDraft
	}
	delete(f.stories, id)
	delete(f.status, id)
	return nil
}

func (f *fakeStore) PingContext(ctx context.Context) error {
	return f.pingErr
}

func (f *fakeStore) Close() error { return nil }

const validBundle = `{"slug":"test-story","title":"Test Title","dek":"A test story","topic_tags":["test"],"status":"draft","published_at":null,"datasets":[{"id":"ds1","columns":[{"name":"x","type":"number"}],"rows":[{"x":1}],"source_url":"https://example.com","publisher":"Test Publisher","license":"CC BY 4.0","retrieved_at":"2024-01-01T00:00:00Z"}],"visuals":[{"id":"v1","dataset_id":"ds1","caption":"cap","title":"x at a glance","provenance":{"columns":["x"],"n":1},"vega_lite":{"mark":"point","encoding":{"x":{"field":"x","type":"quantitative"}}}}],"articles":[]}`

func newHandler(fs *fakeStore) http.Handler {
	return Handler(fs, "testtoken")
}

func TestHealthz(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("GET", "/api/healthz", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Errorf("expected 200, got %d", w.Code)
	}
}

func TestHealthzUnhealthy(t *testing.T) {
	fs := newFakeStore()
	fs.pingErr = errors.New("db down")
	h := newHandler(fs)
	r := httptest.NewRequest("GET", "/api/healthz", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusServiceUnavailable {
		t.Errorf("expected 503, got %d", w.Code)
	}
}

func TestSchema(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("GET", "/api/schema", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	if ct := w.Header().Get("Content-Type"); ct != "application/json" {
		t.Errorf("expected application/json, got %q", ct)
	}
	// Body must be byte-identical to the schema the binary enforces — that
	// byte-equality is the whole point: dry-run validates against exactly this.
	if !bytes.Equal(w.Body.Bytes(), validate.SchemaBytes()) {
		t.Error("served schema is not byte-equal to validate.SchemaBytes()")
	}
	// And it must parse as the expected JSON Schema document.
	var doc map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &doc); err != nil {
		t.Fatalf("served schema is not valid JSON: %v", err)
	}
	if _, ok := doc["$schema"]; !ok {
		if _, ok := doc["properties"]; !ok {
			t.Error("served schema lacks both $schema and properties keys")
		}
	}
}

func TestCreateStoryUnauthorized(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("POST", "/api/stories", strings.NewReader(validBundle))
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusUnauthorized {
		t.Errorf("expected 401, got %d", w.Code)
	}
}

func TestCreateStoryWrongToken(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("POST", "/api/stories", strings.NewReader(validBundle))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Authorization", "Bearer wrongtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusUnauthorized {
		t.Errorf("expected 401, got %d", w.Code)
	}
}

func TestCreateStorySuccess(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("POST", "/api/stories", strings.NewReader(validBundle))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Authorization", "Bearer testtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusCreated {
		t.Errorf("expected 201, got %d: body=%s", w.Code, w.Body.String())
	}
	var resp map[string]string
	if err := json.NewDecoder(w.Body).Decode(&resp); err != nil {
		t.Fatal(err)
	}
	if resp["slug"] != "test-story" {
		t.Errorf("expected slug test-story, got %q", resp["slug"])
	}
}

func TestCreateStorySlugConflict(t *testing.T) {
	fs := newFakeStore()
	h := newHandler(fs)

	// First create
	r := httptest.NewRequest("POST", "/api/stories", strings.NewReader(validBundle))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Authorization", "Bearer testtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusCreated {
		t.Fatalf("first create: expected 201, got %d", w.Code)
	}

	// Second create (slug conflict)
	r2 := httptest.NewRequest("POST", "/api/stories", strings.NewReader(validBundle))
	r2.Header.Set("Content-Type", "application/json")
	r2.Header.Set("Authorization", "Bearer testtoken")
	w2 := httptest.NewRecorder()
	h.ServeHTTP(w2, r2)
	if w2.Code != http.StatusConflict {
		t.Errorf("expected 409, got %d", w2.Code)
	}
}

func TestRejectDraftSucceeds(t *testing.T) {
	fs := newFakeStore()
	fs.stories["id1"] = json.RawMessage(`{}`)
	fs.status["id1"] = "draft"
	h := newHandler(fs)

	r := httptest.NewRequest("POST", "/api/stories/id1/reject", nil)
	r.Header.Set("Authorization", "Bearer testtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Errorf("expected 200 rejecting a draft, got %d: %s", w.Code, w.Body.String())
	}
	if _, ok := fs.stories["id1"]; ok {
		t.Error("draft should be deleted after reject")
	}
}

func TestRejectPublishedReturns409(t *testing.T) {
	fs := newFakeStore()
	fs.stories["id1"] = json.RawMessage(`{}`)
	fs.status["id1"] = "published"
	h := newHandler(fs)

	r := httptest.NewRequest("POST", "/api/stories/id1/reject", nil)
	r.Header.Set("Authorization", "Bearer testtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusConflict {
		t.Errorf("expected 409 rejecting a published story, got %d: %s", w.Code, w.Body.String())
	}
	if _, ok := fs.stories["id1"]; !ok {
		t.Error("published story must survive a reject attempt")
	}
}

func TestRejectMissingReturns404(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("POST", "/api/stories/nope/reject", nil)
	r.Header.Set("Authorization", "Bearer testtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusNotFound {
		t.Errorf("expected 404 rejecting a missing story, got %d", w.Code)
	}
}

func TestCreateStoryOversizedBody(t *testing.T) {
	h := newHandler(newFakeStore())
	// Generate >2MiB body
	big := strings.Repeat("x", 3<<20)
	r := httptest.NewRequest("POST", "/api/stories", strings.NewReader(`{"data":"`+big+`"}`))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Authorization", "Bearer testtoken")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusRequestEntityTooLarge {
		t.Errorf("expected 413, got %d", w.Code)
	}
}

// TestGetStoryExposesAgentType confirms the single-story response carries the
// agent_type field through to the client (the store layer is the source of the
// authoritative value; here we assert the API does not strip it).
func TestGetStoryExposesAgentType(t *testing.T) {
	fs := newFakeStore()
	fs.slugs["s1"] = "id1"
	fs.status["id1"] = "published"
	fs.stories["id1"] = json.RawMessage(`{"slug":"s1","agent_type":"journalist"}`)
	h := newHandler(fs)

	r := httptest.NewRequest("GET", "/api/stories/s1", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", w.Code, w.Body.String())
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(w.Body.Bytes(), &m); err != nil {
		t.Fatalf("unmarshal response: %v", err)
	}
	if string(m["agent_type"]) != `"journalist"` {
		t.Errorf("expected agent_type \"journalist\" in response, got %s", m["agent_type"])
	}
}

// TestListPublishedSerializesAgentType confirms StorySummary emits the
// agent_type field: a concrete value as-is, and the default genre as JSON null
// (a nil pointer), matching the frontend's `agent_type ?? 'journalist'`.
func TestListPublishedSerializesAgentType(t *testing.T) {
	dataEngineer := "data-engineer"
	fs := newFakeStore()
	fs.published = []store.StorySummary{
		{ID: "a", Slug: "with-agent", Title: "T", Dek: "D", Status: "published", AgentType: &dataEngineer},
		{ID: "b", Slug: "default-agent", Title: "T", Dek: "D", Status: "published", AgentType: nil},
	}
	h := newHandler(fs)

	r := httptest.NewRequest("GET", "/api/stories", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var got []map[string]json.RawMessage
	if err := json.Unmarshal(w.Body.Bytes(), &got); err != nil {
		t.Fatalf("unmarshal list: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("expected 2 summaries, got %d", len(got))
	}
	if string(got[0]["agent_type"]) != `"data-engineer"` {
		t.Errorf("summary[0].agent_type = %s, want \"data-engineer\"", got[0]["agent_type"])
	}
	if string(got[1]["agent_type"]) != "null" {
		t.Errorf("summary[1].agent_type = %s, want null", got[1]["agent_type"])
	}
}

// TestListPublishedSerializesGenrePreview confirms StorySummary emits the
// genre_preview teaser when present (market-research) and omits the field
// entirely when nil (journalist / default genre), keeping journalist summaries
// byte-unchanged.
func TestListPublishedSerializesGenrePreview(t *testing.T) {
	mr := "market-research"
	preview := json.RawMessage(`{"as_of":"2026-06-12T21:00:00Z","headline":"S&P 500 — The level series"}`)
	fs := newFakeStore()
	fs.published = []store.StorySummary{
		{ID: "a", Slug: "mr", Title: "T", Dek: "D", Status: "published", AgentType: &mr, GenrePreview: &preview},
		{ID: "b", Slug: "journo", Title: "T", Dek: "D", Status: "published", AgentType: nil},
	}
	h := newHandler(fs)

	r := httptest.NewRequest("GET", "/api/stories", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	var got []map[string]json.RawMessage
	if err := json.Unmarshal(w.Body.Bytes(), &got); err != nil {
		t.Fatalf("unmarshal list: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("expected 2 summaries, got %d", len(got))
	}
	// Market-research summary carries the preview with as_of + headline.
	gp, ok := got[0]["genre_preview"]
	if !ok {
		t.Fatal("market-research summary missing genre_preview")
	}
	var prev struct {
		AsOf     string `json:"as_of"`
		Headline string `json:"headline"`
	}
	if err := json.Unmarshal(gp, &prev); err != nil {
		t.Fatalf("unmarshal genre_preview: %v", err)
	}
	if prev.AsOf == "" || prev.Headline == "" {
		t.Errorf("expected as_of + headline in genre_preview, got %+v", prev)
	}
	// Journalist summary omits the field entirely (omitempty on a nil pointer).
	if _, present := got[1]["genre_preview"]; present {
		t.Errorf("journalist summary must omit genre_preview, got %s", got[1]["genre_preview"])
	}
}

func TestCORSPreflight(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("OPTIONS", "/api/stories", nil)
	r.Header.Set("Origin", "http://localhost:5173")
	r.Header.Set("Access-Control-Request-Method", "POST")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusNoContent {
		t.Errorf("expected 204, got %d", w.Code)
	}
	if w.Header().Get("Access-Control-Allow-Origin") != "http://localhost:5173" {
		t.Error("missing CORS header")
	}
}

func TestCORSNonFrontendOriginBlocked(t *testing.T) {
	h := newHandler(newFakeStore())
	r := httptest.NewRequest("GET", "/api/healthz", nil)
	r.Header.Set("Origin", "http://evil.com")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Header().Get("Access-Control-Allow-Origin") != "" {
		t.Error("should not set CORS header for unknown origin")
	}
}

func TestCORSCustomAllowlist(t *testing.T) {
	h := Handler(newFakeStore(), "testtoken", "https://app.example.com", "https://admin.example.com")

	// A configured origin is allowed.
	r := httptest.NewRequest("GET", "/api/healthz", nil)
	r.Header.Set("Origin", "https://admin.example.com")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if got := w.Header().Get("Access-Control-Allow-Origin"); got != "https://admin.example.com" {
		t.Errorf("expected configured origin echoed, got %q", got)
	}

	// The default localhost origin is NOT implicitly allowed once an
	// allowlist is supplied.
	r = httptest.NewRequest("GET", "/api/healthz", nil)
	r.Header.Set("Origin", "http://localhost:5173")
	w = httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if got := w.Header().Get("Access-Control-Allow-Origin"); got != "" {
		t.Errorf("localhost should not be allowed under custom allowlist, got %q", got)
	}
}
