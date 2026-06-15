package store

import (
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"sync"
	"testing"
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

func makeBundle(slug string, tags []string) json.RawMessage {
	tagsJSON, _ := json.Marshal(tags)
	if tags == nil {
		tagsJSON = []byte("[]")
	}
	return json.RawMessage(`{"slug":"` + slug + `","title":"T","dek":"D","narrative_md":"## H","topic_tags":` + string(tagsJSON) + `,"status":"draft","published_at":null,"datasets":[{"id":"ds1","columns":[{"name":"x","type":"number"}],"rows":[{"x":1}],"source_url":"https://example.com","publisher":"P","license":"CC BY 4.0","retrieved_at":"2024-01-01T00:00:00Z","methodology_note":"m","derived_from":[]}],"visuals":[{"id":"v1","dataset_id":"ds1","caption":"c","vega_lite":{"mark":"point","encoding":{"x":{"field":"x","type":"quantitative"}}}}],"articles":[]}`)
}
