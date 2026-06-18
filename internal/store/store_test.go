package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func tempStore(t *testing.T) *Store {
	t.Helper()
	dir := t.TempDir()
	st, err := New(filepath.Join(dir, "test.db"))
	if err != nil {
		t.Fatalf("New: %v", err)
	}
	t.Cleanup(func() { st.Close() })
	return st
}

var minimalBundle = json.RawMessage(`{
    "slug":"test-story","title":"Test","dek":"A test story","narrative_md":"## Hello","topic_tags":["test"],
    "status":"draft","published_at":null,
    "datasets":[{"id":"ds1","columns":[{"name":"x","type":"number"}],"rows":[{"x":1}],
        "source_url":"https://example.com","publisher":"Test","license":"CC BY 4.0","retrieved_at":"2024-01-01T00:00:00Z","methodology_note":"test","derived_from":[]}],
    "visuals":[{"id":"v1","dataset_id":"ds1","caption":"cap","vega_lite":{"mark":"point","encoding":{"x":{"field":"x","type":"quantitative"}}}}],
    "articles":[]
}`)

func TestCreateGet(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	err := st.Create(ctx, "id1", "slug1", "Title", "Dek", []string{"tag1"}, minimalBundle)
	if err != nil {
		t.Fatalf("Create: %v", err)
	}

	bundle, status, err := st.GetByID(ctx, "id1")
	if err != nil {
		t.Fatalf("GetByID: %v", err)
	}
	if status != "draft" {
		t.Errorf("expected draft, got %q", status)
	}
	if len(bundle) == 0 {
		t.Error("expected non-empty bundle")
	}
}

func TestSlugConflict(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	if err := st.Create(ctx, "id1", "same-slug", "T", "D", nil, minimalBundle); err != nil {
		t.Fatalf("first Create: %v", err)
	}
	err := st.Create(ctx, "id2", "same-slug", "T", "D", nil, minimalBundle)
	if err != ErrSlugConflict {
		t.Errorf("expected ErrSlugConflict, got %v", err)
	}
}

func TestPublishIdempotent(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	if err := st.Create(ctx, "id1", "slug1", "T", "D", nil, minimalBundle); err != nil {
		t.Fatalf("Create: %v", err)
	}
	if err := st.Publish(ctx, "id1"); err != nil {
		t.Fatalf("first Publish: %v", err)
	}
	// Second publish should succeed (idempotent)
	if err := st.Publish(ctx, "id1"); err != nil {
		t.Errorf("second Publish should be idempotent, got: %v", err)
	}
}

func TestReject(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	if err := st.Create(ctx, "id1", "slug1", "T", "D", nil, minimalBundle); err != nil {
		t.Fatalf("Create: %v", err)
	}
	if err := st.Reject(ctx, "id1"); err != nil {
		t.Fatalf("Reject: %v", err)
	}
	if err := st.Reject(ctx, "id1"); err != ErrNotFound {
		t.Errorf("expected ErrNotFound after reject, got %v", err)
	}
}

func TestRejectPublishedIsProtected(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	if err := st.Create(ctx, "id1", "slug1", "T", "D", nil, minimalBundle); err != nil {
		t.Fatalf("Create: %v", err)
	}
	if err := st.Publish(ctx, "id1"); err != nil {
		t.Fatalf("Publish: %v", err)
	}
	// A published story cannot be rejected — it must remain intact.
	if err := st.Reject(ctx, "id1"); err != ErrNotDraft {
		t.Errorf("expected ErrNotDraft rejecting a published story, got %v", err)
	}
	if _, status, err := st.GetByID(ctx, "id1"); err != nil || status != "published" {
		t.Errorf("published story should survive a reject attempt; got status=%q err=%v", status, err)
	}
}

func TestTagFilter(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	b1 := makeBundle("s1", []string{"alpha"})
	b2 := makeBundle("s2", []string{"beta"})
	if err := st.Create(ctx, "id1", "s1", "T", "D", []string{"alpha"}, b1); err != nil {
		t.Fatal(err)
	}
	if err := st.Create(ctx, "id2", "s2", "T", "D", []string{"beta"}, b2); err != nil {
		t.Fatal(err)
	}
	if err := st.Publish(ctx, "id1"); err != nil {
		t.Fatal(err)
	}
	if err := st.Publish(ctx, "id2"); err != nil {
		t.Fatal(err)
	}

	stories, err := st.ListPublished(ctx, "alpha", 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(stories) != 1 || stories[0].Slug != "s1" {
		t.Errorf("expected 1 story with slug s1, got %v", stories)
	}
}

func TestEmptyListReturnsSlice(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	stories, err := st.ListPublished(ctx, "", 0)
	if err != nil {
		t.Fatal(err)
	}
	if stories == nil {
		t.Error("expected non-nil slice for empty list")
	}
	if len(stories) != 0 {
		t.Errorf("expected empty slice, got %d items", len(stories))
	}
}

func TestConcurrentCreatePublish(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()
	var wg sync.WaitGroup
	errs := make(chan error, 20)

	for i := 0; i < 10; i++ {
		wg.Add(1)
		go func(n int) {
			defer wg.Done()
			id := fmt.Sprintf("id%d", n)
			slug := fmt.Sprintf("slug%d", n)
			b := makeBundle(slug, nil)
			if err := st.Create(ctx, id, slug, "T", "D", nil, b); err != nil {
				errs <- fmt.Errorf("Create %d: %w", n, err)
				return
			}
			if err := st.Publish(ctx, id); err != nil {
				errs <- fmt.Errorf("Publish %d: %w", n, err)
			}
		}(i)
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		t.Error(err)
	}
}

// columnExists reports whether the named column is present on the stories table.
func columnExists(t *testing.T, st *Store, col string) bool {
	t.Helper()
	rows, err := st.db.Query(`PRAGMA table_info(stories)`)
	if err != nil {
		t.Fatalf("PRAGMA table_info: %v", err)
	}
	defer rows.Close()
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			t.Fatalf("scan table_info: %v", err)
		}
		if name == col {
			return true
		}
	}
	return false
}

// userVersion returns the current PRAGMA user_version of the store's db.
func userVersion(t *testing.T, st *Store) int {
	t.Helper()
	var v int
	if err := st.db.QueryRow(`PRAGMA user_version`).Scan(&v); err != nil {
		t.Fatalf("PRAGMA user_version: %v", err)
	}
	return v
}

func TestMigrationAddsAgentTypeColumn(t *testing.T) {
	st := tempStore(t)
	if !columnExists(t, st, "agent_type") {
		t.Fatal("agent_type column missing after migration on a fresh db")
	}
	if got := userVersion(t, st); got != len(migrations) {
		t.Errorf("user_version = %d, want %d", got, len(migrations))
	}
}

// TestMigrationFromV1 simulates an existing db created at schema v1 (before the
// agent_type column existed) and confirms the v2 migration adds the column,
// leaves pre-existing rows NULL, and keeps the read path working.
func TestMigrationFromV1(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	dsn := filepath.Join(dir, "v1.db")

	// Stand up a db at exactly v1: apply only the first migration and stamp
	// user_version=1, then insert a row through the v1 schema (no agent_type).
	raw, err := sql.Open("sqlite", dsn)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	if _, err := raw.Exec(migrations[0]); err != nil {
		t.Fatalf("apply v1: %v", err)
	}
	if _, err := raw.Exec(`PRAGMA user_version = 1`); err != nil {
		t.Fatalf("stamp v1: %v", err)
	}
	now := time.Now().UTC().Format(time.RFC3339)
	if _, err := raw.Exec(
		`INSERT INTO stories (id, slug, title, dek, status, published_at, topic_tags, bundle, created_at)
         VALUES ('old1','old-slug','Old','Dek','published',?, '["t"]', ?, ?)`,
		now, string(makeBundle("old-slug", []string{"t"})), now,
	); err != nil {
		t.Fatalf("insert v1 row: %v", err)
	}
	if err := raw.Close(); err != nil {
		t.Fatalf("close raw: %v", err)
	}

	// Re-open through the store, which runs the v2 migration.
	st, err := New(dsn)
	if err != nil {
		t.Fatalf("New (migrate from v1): %v", err)
	}
	t.Cleanup(func() { st.Close() })

	if !columnExists(t, st, "agent_type") {
		t.Fatal("agent_type column missing after migrating from v1")
	}
	if got := userVersion(t, st); got != len(migrations) {
		t.Errorf("user_version = %d, want %d", got, len(migrations))
	}

	// The pre-existing row must read back as the default genre (NULL/nil).
	summaries, err := st.ListPublished(ctx, "", 0)
	if err != nil {
		t.Fatalf("ListPublished: %v", err)
	}
	if len(summaries) != 1 {
		t.Fatalf("expected 1 published story, got %d", len(summaries))
	}
	if summaries[0].AgentType != nil {
		t.Errorf("pre-existing row should have nil AgentType, got %q", *summaries[0].AgentType)
	}
	if _, _, err := st.GetBySlug(ctx, "old-slug"); err != nil {
		t.Fatalf("GetBySlug after migration: %v", err)
	}
}

func TestMigrationIdempotent(t *testing.T) {
	dir := t.TempDir()
	dsn := filepath.Join(dir, "idem.db")
	st1, err := New(dsn)
	if err != nil {
		t.Fatalf("first New: %v", err)
	}
	st1.Close()
	// Re-running migrations on the same db must not error (user_version guards).
	st2, err := New(dsn)
	if err != nil {
		t.Fatalf("second New (idempotent migrate): %v", err)
	}
	defer st2.Close()
	if got := userVersion(t, st2); got != len(migrations) {
		t.Errorf("user_version = %d, want %d", got, len(migrations))
	}
}

func TestAgentTypeAbsentStoresNull(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()
	// makeBundle emits no agent_type field.
	if err := st.Create(ctx, "id1", "no-agent", "T", "D", nil, makeBundle("no-agent", nil)); err != nil {
		t.Fatalf("Create: %v", err)
	}

	var at sql.NullString
	if err := st.db.QueryRow(`SELECT agent_type FROM stories WHERE id='id1'`).Scan(&at); err != nil {
		t.Fatalf("select agent_type: %v", err)
	}
	if at.Valid {
		t.Errorf("expected NULL agent_type for an absent field, got %q", at.String)
	}

	// Get path resolves NULL to JSON null.
	bundle, _, err := st.GetByID(ctx, "id1")
	if err != nil {
		t.Fatalf("GetByID: %v", err)
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(bundle, &m); err != nil {
		t.Fatalf("unmarshal bundle: %v", err)
	}
	if string(m["agent_type"]) != "null" {
		t.Errorf("expected agent_type null in served bundle, got %s", m["agent_type"])
	}
}

func TestAgentTypeEmptyStringStoresNull(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()
	b := bundleWithAgentType("empty-agent", "")
	if err := st.Create(ctx, "id1", "empty-agent", "T", "D", nil, b); err != nil {
		t.Fatalf("Create: %v", err)
	}
	var at sql.NullString
	if err := st.db.QueryRow(`SELECT agent_type FROM stories WHERE id='id1'`).Scan(&at); err != nil {
		t.Fatalf("select agent_type: %v", err)
	}
	if at.Valid {
		t.Errorf("empty agent_type must store NULL, got %q", at.String)
	}
}

func TestAgentTypePresentStored(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()
	b := bundleWithAgentType("journo", "journalist")
	if err := st.Create(ctx, "id1", "journo", "T", "D", nil, b); err != nil {
		t.Fatalf("Create: %v", err)
	}
	var at sql.NullString
	if err := st.db.QueryRow(`SELECT agent_type FROM stories WHERE id='id1'`).Scan(&at); err != nil {
		t.Fatalf("select agent_type: %v", err)
	}
	if !at.Valid || at.String != "journalist" {
		t.Errorf("expected stored agent_type 'journalist', got valid=%v %q", at.Valid, at.String)
	}

	// Read paths surface the stored value.
	bundle, _, err := st.GetByID(ctx, "id1")
	if err != nil {
		t.Fatalf("GetByID: %v", err)
	}
	var m map[string]json.RawMessage
	_ = json.Unmarshal(bundle, &m)
	if string(m["agent_type"]) != `"journalist"` {
		t.Errorf("expected agent_type \"journalist\" in served bundle, got %s", m["agent_type"])
	}
}

// TestAgentTypeForwardCompatible inserts directly at the store layer (bypassing
// validate, which would reject a non-journalist genre) to confirm the column
// faithfully round-trips an arbitrary future agent_type.
func TestAgentTypeForwardCompatible(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()
	b := bundleWithAgentType("consult", "data-engineer")
	if err := st.Create(ctx, "id1", "consult", "T", "D", nil, b); err != nil {
		t.Fatalf("Create: %v", err)
	}
	if err := st.Publish(ctx, "id1"); err != nil {
		t.Fatalf("Publish: %v", err)
	}
	summaries, err := st.ListPublished(ctx, "", 0)
	if err != nil {
		t.Fatalf("ListPublished: %v", err)
	}
	if len(summaries) != 1 || summaries[0].AgentType == nil || *summaries[0].AgentType != "data-engineer" {
		t.Errorf("expected summary AgentType 'data-engineer', got %+v", summaries[0])
	}
}

// TestGenrePreviewMarketResearch confirms a market-research summary carries a
// non-nil GenrePreview with the payload's as_of and a name + heading headline,
// while a default-genre (journalist) summary leaves GenrePreview nil so its JSON
// omits the field entirely.
func TestGenrePreviewMarketResearch(t *testing.T) {
	st := tempStore(t)
	ctx := context.Background()

	mr := bundleWithMarketResearchPayload("mr-slug", "2026-06-12T21:00:00Z", "S&P 500", "The level series over the window")
	if err := st.Create(ctx, "mr1", "mr-slug", "T", "D", nil, mr); err != nil {
		t.Fatalf("Create mr: %v", err)
	}
	// A journalist row (no agent_type) for the negative case.
	if err := st.Create(ctx, "jo1", "jo-slug", "T", "D", nil, makeBundle("jo-slug", nil)); err != nil {
		t.Fatalf("Create journalist: %v", err)
	}
	if err := st.Publish(ctx, "mr1"); err != nil {
		t.Fatalf("Publish mr: %v", err)
	}
	if err := st.Publish(ctx, "jo1"); err != nil {
		t.Fatalf("Publish journalist: %v", err)
	}

	summaries, err := st.ListPublished(ctx, "", 0)
	if err != nil {
		t.Fatalf("ListPublished: %v", err)
	}
	byID := map[string]StorySummary{}
	for _, s := range summaries {
		byID[s.ID] = s
	}

	// Market-research: non-nil preview with as_of + headline.
	mrSum, ok := byID["mr1"]
	if !ok {
		t.Fatal("market-research summary missing from list")
	}
	if mrSum.GenrePreview == nil {
		t.Fatal("expected non-nil GenrePreview for market-research summary")
	}
	var prev struct {
		AsOf     string `json:"as_of"`
		Headline string `json:"headline"`
	}
	if err := json.Unmarshal(*mrSum.GenrePreview, &prev); err != nil {
		t.Fatalf("unmarshal preview: %v", err)
	}
	if prev.AsOf != "2026-06-12T21:00:00Z" {
		t.Errorf("preview as_of = %q, want 2026-06-12T21:00:00Z", prev.AsOf)
	}
	if prev.Headline != "S&P 500 — The level series over the window" {
		t.Errorf("preview headline = %q, want 'S&P 500 — The level series over the window'", prev.Headline)
	}

	// Journalist: nil preview, and crucially the marshaled JSON omits the field.
	joSum, ok := byID["jo1"]
	if !ok {
		t.Fatal("journalist summary missing from list")
	}
	if joSum.GenrePreview != nil {
		t.Errorf("expected nil GenrePreview for journalist summary, got %s", *joSum.GenrePreview)
	}
	raw, err := json.Marshal(joSum)
	if err != nil {
		t.Fatalf("marshal journalist summary: %v", err)
	}
	if string(raw) == "" || contains(string(raw), "genre_preview") {
		t.Errorf("journalist summary JSON must omit genre_preview, got %s", raw)
	}
}

func contains(haystack, needle string) bool {
	return len(haystack) >= len(needle) && (func() bool {
		for i := 0; i+len(needle) <= len(haystack); i++ {
			if haystack[i:i+len(needle)] == needle {
				return true
			}
		}
		return false
	})()
}

// bundleWithMarketResearchPayload builds a minimal bundle carrying the
// market-research agent_type plus a payload with the fields the preview reads.
func bundleWithMarketResearchPayload(slug, asOf, name, heading string) json.RawMessage {
	base := string(makeBundle(slug, nil))
	asOfJSON, _ := json.Marshal(asOf)
	nameJSON, _ := json.Marshal(name)
	headingJSON, _ := json.Marshal(heading)
	payload := `,"agent_type":"market-research","payload":{"as_of":` + string(asOfJSON) +
		`,"subject":{"name":` + string(nameJSON) + `},"sections":[{"heading":` + string(headingJSON) + `}]}`
	// Splice the agent_type + payload before the closing brace.
	return json.RawMessage(base[:len(base)-1] + payload + `}`)
}

// bundleWithAgentType builds a minimal valid bundle shape with an agent_type
// field set to the given value (omit by passing "" — but note "" here is
// emitted explicitly as agent_type:"" to exercise empty-string handling).
func bundleWithAgentType(slug, agentType string) json.RawMessage {
	base := string(makeBundle(slug, nil))
	// Splice agent_type right after the opening brace.
	atJSON, _ := json.Marshal(agentType)
	return json.RawMessage(`{"agent_type":` + string(atJSON) + `,` + base[1:])
}

func makeBundle(slug string, tags []string) json.RawMessage {
	tagsJSON, _ := json.Marshal(tags)
	if tags == nil {
		tagsJSON = []byte("[]")
	}
	return json.RawMessage(`{"slug":"` + slug + `","title":"T","dek":"D","narrative_md":"## H","topic_tags":` + string(tagsJSON) + `,"status":"draft","published_at":null,"datasets":[{"id":"ds1","columns":[{"name":"x","type":"number"}],"rows":[{"x":1}],"source_url":"https://example.com","publisher":"P","license":"CC BY 4.0","retrieved_at":"2024-01-01T00:00:00Z","methodology_note":"m","derived_from":[]}],"visuals":[{"id":"v1","dataset_id":"ds1","caption":"c","vega_lite":{"mark":"point","encoding":{"x":{"field":"x","type":"quantitative"}}}}],"articles":[]}`)
}
