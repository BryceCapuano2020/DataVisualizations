// Package store provides SQLite-backed persistence for Story bundles.
package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

// ErrNotFound is returned when a story cannot be located.
var ErrNotFound = errors.New("story not found")

// ErrSlugConflict is returned on a UNIQUE constraint violation for slug.
var ErrSlugConflict = errors.New("slug already exists")

// ErrNotDraft is returned when an operation valid only for drafts (e.g. Reject)
// targets a story that exists but is not in 'draft' status (e.g. published).
var ErrNotDraft = errors.New("story is not a draft")

// StorySummary is returned in list endpoints — no bundle payload.
type StorySummary struct {
	ID     string `json:"id"`
	Slug   string `json:"slug"`
	Title  string `json:"title"`
	Dek    string `json:"dek"`
	Status string `json:"status"`
	// AgentType is the authoring agent's genre. NULL in storage means the
	// default (journalist); we surface that as a nil pointer / null JSON so the
	// frontend can resolve it with `agent_type ?? 'journalist'`.
	AgentType   *string   `json:"agent_type"`
	PublishedAt *string   `json:"published_at"`
	TopicTags   []string  `json:"topic_tags"`
	CreatedAt   time.Time `json:"created_at"`
	// GenrePreview is a small, genre-specific teaser extracted from the stored
	// bundle's payload at scan time — currently only for market-research rows (an
	// as_of + one-line headline). It is nil (omitted from JSON) for journalist /
	// default-genre rows, so their summaries are byte-unchanged.
	GenrePreview *json.RawMessage `json:"genre_preview,omitempty"`
}

// genrePreviewTrigger is the agent_type that gets a GenrePreview teaser. It must
// equal validate.genreMarketResearch (the canonical source of truth, unexported
// there); the const is mirrored here so the trigger reads from a named symbol
// rather than a bare literal. TestGenrePreviewTriggerMatchesValidate could pin
// this, but validate's const is unexported; keep this comment as the link.
const genrePreviewTrigger = "market-research"

// marketResearchPreview is the small, stable teaser we surface for a
// market-research summary card: the explainer's as-of plus a one-line headline.
type marketResearchPreview struct {
	AsOf     string `json:"as_of"`
	Headline string `json:"headline"`
}

// extractGenrePreview parses just enough of a stored market-research bundle to
// build a tiny preview teaser. It is deliberately tolerant: a malformed bundle,
// or a payload missing pieces, yields whatever can be assembled — and a wholly
// empty result (no as_of and no headline) returns nil so the field is omitted.
func extractGenrePreview(bundle string) *json.RawMessage {
	var probe struct {
		Payload struct {
			AsOf    string `json:"as_of"`
			Subject struct {
				Name string `json:"name"`
			} `json:"subject"`
			Sections []struct {
				Heading string `json:"heading"`
			} `json:"sections"`
		} `json:"payload"`
	}
	// A malformed bundle is the read path's concern, not ours; on a parse failure
	// we simply produce no preview.
	if err := json.Unmarshal([]byte(bundle), &probe); err != nil {
		return nil
	}
	headline := probe.Payload.Subject.Name
	if len(probe.Payload.Sections) > 0 && probe.Payload.Sections[0].Heading != "" {
		if headline != "" {
			headline += " — " + probe.Payload.Sections[0].Heading
		} else {
			headline = probe.Payload.Sections[0].Heading
		}
	}
	if probe.Payload.AsOf == "" && headline == "" {
		return nil
	}
	raw, err := json.Marshal(marketResearchPreview{AsOf: probe.Payload.AsOf, Headline: headline})
	if err != nil {
		return nil
	}
	msg := json.RawMessage(raw)
	return &msg
}

// Store holds the database connection and prepared statements.
type Store struct {
	db *sql.DB
}

// New opens (or creates) the SQLite database at dsn, runs migrations, and
// returns a ready Store.
func New(dsn string) (*Store, error) {
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open db: %w", err)
	}
	if err := db.Ping(); err != nil {
		return nil, fmt.Errorf("ping db: %w", err)
	}

	db.SetMaxOpenConns(1)

	// Set pragmas in order.
	for _, pragma := range []string{
		`PRAGMA journal_mode=WAL`,
		`PRAGMA busy_timeout=5000`,
		`PRAGMA foreign_keys=ON`,
		`PRAGMA synchronous=NORMAL`,
	} {
		if _, err := db.Exec(pragma); err != nil {
			return nil, fmt.Errorf("pragma %q: %w", pragma, err)
		}
	}

	if err := migrate(db); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}
	return &Store{db: db}, nil
}

// Close releases the underlying database connection.
func (s *Store) Close() error { return s.db.Close() }

// PingContext delegates to the underlying sql.DB PingContext.
func (s *Store) PingContext(ctx context.Context) error {
	return s.db.PingContext(ctx)
}

var migrations = []string{
	// v1: initial schema
	`CREATE TABLE IF NOT EXISTS stories (
    id           TEXT PRIMARY KEY,
    slug         TEXT NOT NULL UNIQUE,
    title        TEXT NOT NULL,
    dek          TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft',
    published_at TEXT,
    topic_tags   TEXT NOT NULL DEFAULT '[]',
    bundle       TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stories_status       ON stories(status);
CREATE INDEX IF NOT EXISTS idx_stories_published_at ON stories(published_at DESC);`,

	// v2: additive nullable agent_type column. NULL means the default genre
	// (journalist); existing rows are intentionally left NULL (no backfill).
	`ALTER TABLE stories ADD COLUMN agent_type TEXT`,
}

func migrate(db *sql.DB) error {
	var version int
	if err := db.QueryRow("PRAGMA user_version").Scan(&version); err != nil {
		return fmt.Errorf("get user_version: %w", err)
	}
	for i := version; i < len(migrations); i++ {
		tx, err := db.Begin()
		if err != nil {
			return fmt.Errorf("begin migration %d: %w", i+1, err)
		}
		if _, err := tx.Exec(migrations[i]); err != nil {
			_ = tx.Rollback()
			return fmt.Errorf("migration %d: %w", i+1, err)
		}
		if _, err := tx.Exec(fmt.Sprintf("PRAGMA user_version = %d", i+1)); err != nil {
			_ = tx.Rollback()
			return fmt.Errorf("set user_version %d: %w", i+1, err)
		}
		if err := tx.Commit(); err != nil {
			return fmt.Errorf("commit migration %d: %w", i+1, err)
		}
		log.Printf("store: applied migration v%d", i+1)
	}
	return nil
}

// Create inserts a new story as status="draft". Returns ErrSlugConflict on
// a duplicate slug.
func (s *Store) Create(ctx context.Context, id, slug, title, dek string, topicTags []string, bundle json.RawMessage) error {
	tagsJSON, err := json.Marshal(topicTags)
	if err != nil {
		return fmt.Errorf("marshal tags: %w", err)
	}
	now := time.Now().UTC().Format(time.RFC3339)
	_, err = s.db.ExecContext(ctx,
		`INSERT INTO stories (id, slug, title, dek, status, published_at, topic_tags, bundle, created_at, agent_type)
         VALUES (?, ?, ?, ?, 'draft', NULL, ?, ?, ?, ?)`,
		id, slug, title, dek, string(tagsJSON), string(bundle), now, agentTypeFromBundle(bundle),
	)
	if err != nil {
		if strings.Contains(err.Error(), "UNIQUE constraint failed") {
			return ErrSlugConflict
		}
		return fmt.Errorf("insert story: %w", err)
	}
	return nil
}

// agentTypeFromBundle extracts the bundle's agent_type for the storage column.
// An absent or empty agent_type maps to SQL NULL so that NULL is the single
// canonical representation of the default genre (journalist) — we never store
// the empty string.
func agentTypeFromBundle(bundle json.RawMessage) sql.NullString {
	var probe struct {
		AgentType string `json:"agent_type"`
	}
	// A malformed bundle is the validator's concern, not the store's; on a parse
	// failure we fall through to NULL (default genre).
	_ = json.Unmarshal(bundle, &probe)
	if probe.AgentType == "" {
		return sql.NullString{}
	}
	return sql.NullString{String: probe.AgentType, Valid: true}
}

// GetBySlug returns the full bundle JSON for a story by slug.
// Returns ErrNotFound if no matching story exists.
func (s *Store) GetBySlug(ctx context.Context, slug string) (json.RawMessage, string, error) {
	var bundle, status string
	var publishedAt, agentType sql.NullString
	err := s.db.QueryRowContext(ctx,
		`SELECT bundle, status, published_at, agent_type FROM stories WHERE slug = ?`, slug,
	).Scan(&bundle, &status, &publishedAt, &agentType)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, "", ErrNotFound
	}
	if err != nil {
		return nil, "", fmt.Errorf("get by slug: %w", err)
	}
	// The stored bundle is frozen at submission time (status="draft",
	// published_at=null). The columns are the authoritative lifecycle/genre
	// state, so patch them back into the served JSON.
	patched, err := patchLifecycle(json.RawMessage(bundle), status, publishedAt, agentType)
	if err != nil {
		return nil, "", err
	}
	return patched, status, nil
}

// patchLifecycle overrides the status, published_at, and agent_type fields of a
// stored bundle with the authoritative column values, leaving all other fields
// intact. The agent_type column is the canonical genre signal: a NULL column
// (the default, journalist) is emitted as JSON null so the frontend resolves it
// with `agent_type ?? 'journalist'`.
func patchLifecycle(bundle json.RawMessage, status string, publishedAt, agentType sql.NullString) (json.RawMessage, error) {
	var m map[string]json.RawMessage
	if err := json.Unmarshal(bundle, &m); err != nil {
		return nil, fmt.Errorf("patch lifecycle: %w", err)
	}
	statusJSON, _ := json.Marshal(status)
	m["status"] = statusJSON
	if publishedAt.Valid {
		pubJSON, _ := json.Marshal(publishedAt.String)
		m["published_at"] = pubJSON
	} else {
		m["published_at"] = json.RawMessage("null")
	}
	if agentType.Valid {
		atJSON, _ := json.Marshal(agentType.String)
		m["agent_type"] = atJSON
	} else {
		m["agent_type"] = json.RawMessage("null")
	}
	return json.Marshal(m)
}

// GetByID returns the bundle JSON and status for a story by id. The agent_type
// column (the canonical genre signal) is patched into the returned bundle so
// draft consumers see the same authoritative agent_type as published consumers.
func (s *Store) GetByID(ctx context.Context, id string) (json.RawMessage, string, error) {
	var bundle, status string
	var agentType sql.NullString
	err := s.db.QueryRowContext(ctx,
		`SELECT bundle, status, agent_type FROM stories WHERE id = ?`, id,
	).Scan(&bundle, &status, &agentType)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, "", ErrNotFound
	}
	if err != nil {
		return nil, "", fmt.Errorf("get by id: %w", err)
	}
	patched, err := patchAgentType(json.RawMessage(bundle), agentType)
	if err != nil {
		return nil, "", err
	}
	return patched, status, nil
}

// patchAgentType overrides only the agent_type field of a stored bundle with the
// authoritative column value (NULL => JSON null), leaving every other field —
// including lifecycle fields — untouched.
func patchAgentType(bundle json.RawMessage, agentType sql.NullString) (json.RawMessage, error) {
	var m map[string]json.RawMessage
	if err := json.Unmarshal(bundle, &m); err != nil {
		return nil, fmt.Errorf("patch agent_type: %w", err)
	}
	if agentType.Valid {
		atJSON, _ := json.Marshal(agentType.String)
		m["agent_type"] = atJSON
	} else {
		m["agent_type"] = json.RawMessage("null")
	}
	return json.Marshal(m)
}

// ListPublished returns published story summaries, newest first.
// If tagFilter is non-empty only stories whose topic_tags contain it are returned.
// limit <= 0 means no limit.
func (s *Store) ListPublished(ctx context.Context, tagFilter string, limit int) ([]StorySummary, error) {
	query := `SELECT id, slug, title, dek, status, published_at, topic_tags, created_at, agent_type, bundle
              FROM stories
              WHERE status = 'published'`
	args := []any{}

	if tagFilter != "" {
		// SQLite JSON array: json_each unpacks the array and we match the value.
		query += ` AND EXISTS (
            SELECT 1 FROM json_each(topic_tags) WHERE value = ?
        )`
		args = append(args, tagFilter)
	}
	query += ` ORDER BY published_at DESC`
	if limit > 0 {
		query += ` LIMIT ?`
		args = append(args, limit)
	}

	rows, err := s.db.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, fmt.Errorf("list published: %w", err)
	}
	defer rows.Close()
	return scanSummaries(rows)
}

// ListDrafts returns all draft story summaries, newest first.
func (s *Store) ListDrafts(ctx context.Context) ([]StorySummary, error) {
	rows, err := s.db.QueryContext(ctx, `
        SELECT id, slug, title, dek, status, published_at, topic_tags, created_at, agent_type, bundle
        FROM stories
        WHERE status = 'draft'
        ORDER BY created_at DESC`,
	)
	if err != nil {
		return nil, fmt.Errorf("list drafts: %w", err)
	}
	defer rows.Close()
	return scanSummaries(rows)
}

// Publish transitions a story from draft to published and sets published_at.
// Returns ErrNotFound if the story doesn't exist.
func (s *Store) Publish(ctx context.Context, id string) error {
	now := time.Now().UTC().Format(time.RFC3339)
	res, err := s.db.ExecContext(ctx,
		`UPDATE stories SET status='published', published_at=? WHERE id=? AND status='draft'`,
		now, id,
	)
	if err != nil {
		return fmt.Errorf("publish: %w", err)
	}
	n, _ := res.RowsAffected()
	if n == 0 {
		// Either not found or already published — check existence.
		var exists int
		_ = s.db.QueryRowContext(ctx, `SELECT COUNT(1) FROM stories WHERE id=?`, id).Scan(&exists)
		if exists == 0 {
			return ErrNotFound
		}
		// Already published — that's fine, idempotent.
	}
	return nil
}

// Reject permanently deletes a DRAFT story. Published stories are protected:
// rejecting one is a no-op that returns ErrNotDraft (un-publishing is a separate
// concern), and a missing story returns ErrNotFound.
func (s *Store) Reject(ctx context.Context, id string) error {
	res, err := s.db.ExecContext(ctx, `DELETE FROM stories WHERE id=? AND status='draft'`, id)
	if err != nil {
		return fmt.Errorf("reject: %w", err)
	}
	n, _ := res.RowsAffected()
	if n == 0 {
		// Nothing deleted — distinguish "not found" from "exists but not a draft".
		var status string
		switch err := s.db.QueryRowContext(ctx, `SELECT status FROM stories WHERE id=?`, id).Scan(&status); {
		case errors.Is(err, sql.ErrNoRows):
			return ErrNotFound
		case err != nil:
			return fmt.Errorf("reject: %w", err)
		default:
			return ErrNotDraft
		}
	}
	return nil
}

func scanSummaries(rows *sql.Rows) ([]StorySummary, error) {
	var out []StorySummary
	for rows.Next() {
		var s StorySummary
		var publishedAt, agentType sql.NullString
		var tagsJSON, createdAt, bundle string
		if err := rows.Scan(&s.ID, &s.Slug, &s.Title, &s.Dek, &s.Status, &publishedAt, &tagsJSON, &createdAt, &agentType, &bundle); err != nil {
			return nil, fmt.Errorf("scan row: %w", err)
		}
		if publishedAt.Valid {
			s.PublishedAt = &publishedAt.String
		}
		// NULL agent_type (the default genre) stays nil so the JSON emits null,
		// matching the frontend's `agent_type ?? 'journalist'` resolution.
		if agentType.Valid {
			s.AgentType = &agentType.String
		}
		// Only genre-preview-bearing rows pay the bundle-parse cost; journalist /
		// default-genre summaries leave GenrePreview nil (field omitted), so their
		// JSON is byte-unchanged.
		if agentType.Valid && agentType.String == genrePreviewTrigger {
			s.GenrePreview = extractGenrePreview(bundle)
		}
		if err := json.Unmarshal([]byte(tagsJSON), &s.TopicTags); err != nil {
			s.TopicTags = []string{}
		}
		t, _ := time.Parse(time.RFC3339, createdAt)
		s.CreatedAt = t
		out = append(out, s)
	}
	if out == nil {
		out = []StorySummary{}
	}
	return out, rows.Err()
}
